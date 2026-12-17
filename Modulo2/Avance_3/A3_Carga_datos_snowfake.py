"""FleetLogix - Pipeline ETL Automático
Extrae de PostgreSQL, Transforma y Carga en Snowflake
Ejecución diaria automatizada
"""

import psycopg2
import snowflake.connector
from snowflake.connector.pandas_tools import write_pandas
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging
import schedule
import time
import json
from typing import Dict, List, Tuple

# Configuración de logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('etl_pipeline.log'),
        logging.StreamHandler()
    ]
)

# Configuración de conexiones
POSTGRES_CONFIG = {
    'host': 'localhost',
    'database': 'FleetLogix',
    'user': 'postgres',
    'password': '-----',
    'port': 5432
}

SNOWFLAKE_CONFIG = {
    'user': '----',
    'password': '-----.',
    'account': '------',
    'warehouse': 'FLEETLOGIX_WH',
    'database': 'FLEETLOGIX_DW',
    'schema': 'ANALYTICS'
}

class FleetLogixETL:
    def __init__(self):
        self.pg_conn = None
        self.sf_conn = None
        self.batch_id = int(datetime.now().timestamp())
        self.metrics = {
            'records_extracted': 0,
            'records_transformed': 0,
            'records_loaded': 0,
            'errors': 0
        }
    
    def connect_databases(self):
        """Establecer conexiones con PostgreSQL y Snowflake"""
        try:
            # PostgreSQL
            self.pg_conn = psycopg2.connect(**POSTGRES_CONFIG)
            logging.info(" Conectado a PostgreSQL")
        except UnicodeDecodeError as ue:
            mensaje_real = ue.object.decode('latin-1', errors='replace')
            logging.error(f" Error real de PostgreSQL: {mensaje_real}")
            return False
        except Exception as e:
            logging.error(f" Error en PostgreSQL: {e}")
            return False

        try:
            # Snowflake
            self.sf_conn = snowflake.connector.connect(**SNOWFLAKE_CONFIG)
            logging.info(" Conectado a Snowflake")
            return True
        except Exception as e:
            logging.error(f" Error en Snowflake: {e}")
            return False
    
    def extract_daily_data(self) -> pd.DataFrame:
        """Extraer datos del día anterior de PostgreSQL-- """
        logging.info(" Iniciando extracción de datos...")
        
        query = """
          
      SELECT 
            d.delivery_id,
            d.trip_id,
            d.tracking_number,
            d.package_weight_kg,
            d.scheduled_datetime,
            d.delivered_datetime,
            d.recipient_signature,
            d.delivery_status,
            d.customer_name,
            r.destination_city,
            t.departure_datetime,
            t.arrival_datetime,
            t.fuel_consumed_liters,
            r.toll_cost,
            t.vehicle_id,
            t.driver_id,
            t.route_id,
            r.distance_km
        FROM deliveries d
        JOIN trips t ON d.trip_id = t.trip_id
        JOIN routes r ON t.route_id = r.route_id
        WHERE d.delivery_status = 'delivered' AND DATE(d.delivered_datetime) = CURRENT_DATE - INTERVAL '1 day'
          
        
        """
        
        try:
            df = pd.read_sql(query, self.pg_conn)
            self.metrics['records_extracted'] = len(df)
            logging.info(f" Extraídos {len(df)} registros")
            return df
        except Exception as e:
            logging.error(f" Error en extracción: {e}")
            self.metrics['errors'] += 1
            return pd.DataFrame()
    
    def transform_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Transformar datos para el modelo dimensional"""
        logging.info(" Iniciando transformación de datos...")
        
        try:
            # Calcular métricas
            df['delivery_time_minutes'] = (
                (pd.to_datetime(df['delivered_datetime']) - 
                 pd.to_datetime(df['scheduled_datetime'])).dt.total_seconds() / 60
            ).round(2)
            
            df['delay_minutes'] = df['delivery_time_minutes'].apply(
                lambda x: max(0, x) if x > 0 else 0
            )
            
            df['is_on_time'] = df['delay_minutes'] <= 30
            
            # Calcular entregas por hora
            df['trip_duration_hours'] = (
                (pd.to_datetime(df['arrival_datetime']) - 
                 pd.to_datetime(df['departure_datetime'])).dt.total_seconds() / 3600
            ).round(2)
            
            # Agrupar entregas por trip para calcular entregas/hora
            deliveries_per_trip = df.groupby('trip_id').size()
            df['deliveries_in_trip'] = df['trip_id'].map(deliveries_per_trip)
            df['deliveries_per_hour'] = (
                df['deliveries_in_trip'] / df['trip_duration_hours']
            ).round(2)
            
            # Eficiencia de combustible
            df['fuel_efficiency_km_per_liter'] = (
                df['distance_km'] / df['fuel_consumed_liters']
            ).round(2)
            
            # Costo estimado por entrega
            df['cost_per_delivery'] = (
                (df['fuel_consumed_liters'] * 5000 + df['toll_cost']) / 
                df['deliveries_in_trip']
            ).round(2)
            
            # Revenue estimado (ejemplo: $20,000 base + $500 por kg)
            df['revenue_per_delivery'] = (20000 + df['package_weight_kg'] * 500).round(2)
            
            # Validaciones de calidad
            # No permitir tiempos negativos
            df = df[df['delivery_time_minutes'] >= 0]
            
            # No permitir pesos fuera de rango
            df = df[(df['package_weight_kg'] > 0) & (df['package_weight_kg'] < 10000)]
            
            # Manejar cambios históricos (SCD Type 2 para conductor/vehículo)
            df['valid_from'] = pd.to_datetime(df['scheduled_datetime']).dt.date
            df['valid_to'] = pd.to_datetime('9999-12-31')
            df['is_current'] = True
            
            self.metrics['records_transformed'] = len(df)
            logging.info(f" Transformados {len(df)} registros")
            
            return df
            
        except Exception as e:
            logging.error(f" Error en transformación: {e}")
            self.metrics['errors'] += 1
            return pd.DataFrame()
    
    def load_dimensions(self, df: pd.DataFrame):
        """Cargar o actualizar dimensiones en Snowflake"""
        logging.info(" Cargando dimensiones...")
        
        cursor = self.sf_conn.cursor()
        
        try:
            # 1. Obtener clientes actuales en Snowflake para insertar solo los nuevos
            cursor.execute("SELECT COALESCE(MAX(customer_key), 0) FROM dim_customer")
            max_cust_key = cursor.fetchone()[0]
            
            cursor.execute("SELECT DISTINCT customer_name FROM dim_customer")
            existing_customers = {row[0] for row in cursor.fetchall()}
            
            # Filtrar clientes nuevos del DataFrame
            new_customers = (
                df[['customer_name', 'destination_city']]
                .drop_duplicates(subset=['customer_name'])
                .copy()
            )
            new_customers = new_customers[~new_customers['customer_name'].isin(existing_customers)]
            
            if not new_customers.empty:
                new_customers['customer_key'] = range(max_cust_key + 1, max_cust_key + 1 + len(new_customers))
                new_customers['customer_type'] = 'Individual'
                new_customers['city'] = new_customers['destination_city']
                new_customers['first_delivery_date'] = datetime.now().date()
                new_customers['total_deliveries'] = 0
                new_customers['customer_category'] = 'Regular'
                
                cust_rows = list(new_customers[[
                    'customer_key', 'customer_name', 'customer_type', 
                    'city', 'first_delivery_date', 'total_deliveries', 'customer_category'
                ]].itertuples(index=False, name=None))
                
                cursor.executemany("""
                    INSERT INTO dim_customer (
                        customer_key, customer_name, customer_type, city,
                        first_delivery_date, total_deliveries, customer_category
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, cust_rows)
            
            # 2. Actualizar dimensiones SCD Type 2 para los conductores del lote actual
            driver_ids = [int(x) for x in df['driver_id'].dropna().unique()]
            if driver_ids:
                ids_str = ",".join(map(str, driver_ids))
                cursor.execute(f"""
                    UPDATE dim_driver 
                    SET valid_to = CURRENT_DATE() - 1, is_current = FALSE
                    WHERE driver_id IN ({ids_str}) AND is_current = TRUE
                """)
            
            self.sf_conn.commit()
            logging.info(" Dimensiones actualizadas")
            
        except Exception as e:
            logging.error(f" Error cargando dimensiones: {e}")
            self.sf_conn.rollback()
            self.metrics['errors'] += 1
    
    def load_facts(self, df: pd.DataFrame):
     """Cargar hechos en Snowflake"""
     logging.info(" Cargando tabla de hechos...")

     cursor = self.sf_conn.cursor()

     try:
         # Obtener el último delivery_key para continuar la numeración
         cursor.execute("SELECT COALESCE(MAX(delivery_key), 0) FROM fact_deliveries")
         max_deliv_key = cursor.fetchone()[0]

         # Mapear customer_name -> customer_key real desde dim_customer
         cursor.execute("SELECT customer_name, customer_key FROM dim_customer")
         customer_map = dict(cursor.fetchall())

         sched_dt = pd.to_datetime(df['scheduled_datetime'])
         deliv_dt = pd.to_datetime(df['delivered_datetime'])

         fact_df = pd.DataFrame({
             'DELIVERY_KEY': range(max_deliv_key + 1, max_deliv_key + 1 + len(df)),
             'DATE_KEY': sched_dt.dt.strftime('%Y%m%d').astype(int),
             'SCHEDULED_TIME_KEY': sched_dt.dt.hour * 100,
             'DELIVERED_TIME_KEY': deliv_dt.dt.hour * 100,
             'VEHICLE_KEY': df['vehicle_id'].astype(int),
             'DRIVER_KEY': df['driver_id'].astype(int),
             'ROUTE_KEY': df['route_id'].astype(int),
             'CUSTOMER_KEY': df['customer_name'].map(customer_map).fillna(1).astype(int),
             'DELIVERY_ID': df['delivery_id'].astype(int),
             'TRIP_ID': df['trip_id'].astype(int),
             'TRACKING_NUMBER': df['tracking_number'].astype(str),
             'PACKAGE_WEIGHT_KG': df['package_weight_kg'],
             'DISTANCE_KM': df['distance_km'],
             'FUEL_CONSUMED_LITERS': df['fuel_consumed_liters'],
             'DELIVERY_TIME_MINUTES': df['delivery_time_minutes'],
             'DELAY_MINUTES': df['delay_minutes'],
             'DELIVERIES_PER_HOUR': df['deliveries_per_hour'],
             'FUEL_EFFICIENCY_KM_PER_LITER': df['fuel_efficiency_km_per_liter'],
             'COST_PER_DELIVERY': df['cost_per_delivery'],
             'REVENUE_PER_DELIVERY': df['revenue_per_delivery'],
             'IS_ON_TIME': df['is_on_time'].astype(bool),
             'IS_DAMAGED': False,
             'HAS_SIGNATURE': df['recipient_signature'].fillna(False).astype(bool),
             'DELIVERY_STATUS': df['delivery_status'].astype(str),
             'ETL_BATCH_ID': self.batch_id
         })

         # Reemplazar infinitos o NaN numéricos por None/0 para evitar rechazos en Snowflake
         fact_df.replace([np.inf, -np.inf], np.nan, inplace=True)

         success, nchunks, nrows, _ = write_pandas(
             conn=self.sf_conn,
             df=fact_df,
             table_name='FACT_DELIVERIES',
             database=SNOWFLAKE_CONFIG['database'],
             schema=SNOWFLAKE_CONFIG['schema']
         )

         if success:
             self.sf_conn.commit()
             self.metrics['records_loaded'] = nrows
             logging.info(f" Cargados {nrows} registros en fact_deliveries ({nchunks} chunks)")
         else:
             raise Exception("write_pandas devolvió success=False")

     except Exception as e:
         logging.error(f" Error cargando hechos: {e}")
         self.sf_conn.rollback()
         self.metrics['errors'] += 1

    
    def run_etl(self):
        """Ejecutar pipeline ETL completo"""
        start_time = datetime.now()
        logging.info(f" Iniciando ETL - Batch ID: {self.batch_id}")
        
        try:
            # Conectar
            if not self.connect_databases():
                return
            
            # ETL
            df = self.extract_daily_data()
            if not df.empty:
                df_transformed = self.transform_data(df)
                if not df_transformed.empty:
                    self.load_dimensions(df_transformed)
                    self.load_facts(df_transformed)
            
            # Calcular totales para reportes
            self._calculate_daily_totals()
            
            # Cerrar conexiones
            self.close_connections()
            
            # Log final
            duration = (datetime.now() - start_time).total_seconds()
            logging.info(f" ETL completado en {duration:.2f} segundos")
            logging.info(f" Métricas: {json.dumps(self.metrics, indent=2)}")
            
        except Exception as e:
            logging.error(f" Error fatal en ETL: {e}")
            self.metrics['errors'] += 1
            self.close_connections()
    
    def _calculate_daily_totals(self):
        """Pre-calcular totales para reportes rápidos"""
        cursor = self.sf_conn.cursor()
        
        try:
            # Crear tabla de totales si no existe
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS daily_etl_totals (
                    batch_id NUMBER,
                    load_date DATE,
                    total_deliveries NUMBER,
                    on_time_deliveries NUMBER,
                    total_weight_kg FLOAT,
                    total_revenue FLOAT,
                    total_cost FLOAT
                )
            """)
            
            # Insertar totales del día
            cursor.execute("""
                INSERT INTO daily_etl_totals
                SELECT 
                    etl_batch_id,
                    CURRENT_DATE(),
                    COUNT(*),
                    SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END),
                    SUM(package_weight_kg),
                    SUM(revenue_per_delivery),
                    SUM(cost_per_delivery)
                FROM fact_deliveries
                WHERE etl_batch_id = %s
                GROUP BY etl_batch_id
            """, (self.batch_id,))
            
            self.sf_conn.commit()
            logging.info(" Totales diarios calculados")
            
        except Exception as e:
            logging.error(f" Error calculando totales: {e}")
    
    def close_connections(self):
        """Cerrar conexiones a bases de datos"""
        if self.pg_conn:
            self.pg_conn.close()
        if self.sf_conn:
            self.sf_conn.close()
        logging.info(" Conexiones cerradas")

def job():
    """Función para programar con schedule"""
    etl = FleetLogixETL()
    etl.run_etl()

def main():
    """Función principal - Automatización diaria"""
    logging.info(" Pipeline ETL FleetLogix iniciado")
    
    # Programar ejecución diaria a las 2:00 AM
    schedule.every().day.at("02:00").do(job)
    
    logging.info(" ETL programado para ejecutarse diariamente a las 2:00 AM")
    logging.info("Presiona Ctrl+C para detener")
    
    # Ejecutar una vez al inicio (para pruebas)
    job()
    
    # Loop infinito esperando la hora programada
    while True:
        schedule.run_pending()
        time.sleep(60)  # Verificar cada minuto

if __name__ == "__main__":
    main()