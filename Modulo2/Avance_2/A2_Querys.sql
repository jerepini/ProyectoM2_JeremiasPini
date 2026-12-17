
-- =====================================================
-- QUERIES INTERMEDIAS (2 queries)
-- =====================================================


-- Query 6: Promedio de entregas por conductor en los últimos 6 meses
-- Problema de negocio: Medir productividad individual de conductores
SELECT 
    dr.driver_id,
    dr.first_name || ' ' || dr.last_name as conductor,
    COUNT(DISTINCT t.trip_id) as total_viajes,
    COUNT(d.delivery_id) as total_entregas,
    ROUND(COUNT(d.delivery_id)::NUMERIC / NULLIF(COUNT(DISTINCT t.trip_id), 0), 2) as promedio_entregas_por_viaje,
    ROUND(COUNT(d.delivery_id)::NUMERIC / 180, 2) as promedio_entregas_diarias
FROM drivers dr
INNER JOIN trips t ON dr.driver_id = t.driver_id
INNER JOIN deliveries d ON t.trip_id = d.trip_id
WHERE t.departure_datetime >= CURRENT_DATE - INTERVAL '6 months'
    AND t.status = 'completed'
GROUP BY dr.driver_id, dr.first_name, dr.last_name
HAVING COUNT(DISTINCT t.trip_id) >= 10
ORDER BY promedio_entregas_por_viaje DESC;

-- Query 7: Rutas con mayor consumo de combustible por kilómetro
-- Problema de negocio: Identificar rutas ineficientes para optimización
SELECT 
    r.route_code,
    r.origin_city || ' -> ' || r.destination_city as ruta,
    r.distance_km,
    COUNT(t.trip_id) as viajes_realizados,
    AVG(t.fuel_consumed_liters) as promedio_combustible_litros,
    ROUND(AVG(t.fuel_consumed_liters / NULLIF(r.distance_km, 0)) * 100, 2) as litros_por_100km,
    SUM(t.fuel_consumed_liters) as combustible_total
FROM routes r
INNER JOIN trips t ON r.route_id = t.route_id
WHERE t.fuel_consumed_liters IS NOT NULL 
    AND r.distance_km > 0
    AND t.status = 'completed'
GROUP BY r.route_id, r.route_code, r.origin_city, r.destination_city, r.distance_km
HAVING COUNT(t.trip_id) >= 50
ORDER BY litros_por_100km DESC
LIMIT 10;

-- =====================================================
-- QUERIES COMPLEJAS (6 queries)
-- =====================================================

-- Query 9: Costo de mantenimiento por kilómetro recorrido
-- Problema de negocio: Evaluar costo-beneficio de cada tipo de vehículo
WITH vehicle_metrics AS (
    SELECT 
        v.vehicle_id,
        v.vehicle_type,
        v.license_plate,
        COUNT(DISTINCT t.trip_id) as total_viajes,
        SUM(r.distance_km) as km_totales,
        SUM(m.cost) as costo_mantenimiento_total,
        COUNT(DISTINCT m.maintenance_id) as cantidad_mantenimientos
    FROM vehicles v
    LEFT JOIN trips t ON v.vehicle_id = t.vehicle_id
    LEFT JOIN routes r ON t.route_id = r.route_id
    LEFT JOIN maintenance m ON v.vehicle_id = m.vehicle_id
    WHERE t.status = 'completed'
    GROUP BY v.vehicle_id, v.vehicle_type, v.license_plate
)
SELECT 
    vehicle_type,
    COUNT(vehicle_id) as cantidad_vehiculos,
    SUM(total_viajes) as viajes_totales,
    SUM(km_totales) as kilometros_totales,
    SUM(costo_mantenimiento_total) as costo_total_mantenimiento,
    ROUND(SUM(costo_mantenimiento_total) / NULLIF(SUM(km_totales), 0), 2) as costo_por_km,
    ROUND(AVG(costo_mantenimiento_total / NULLIF(cantidad_mantenimientos, 0)), 2) as costo_promedio_por_mantenimiento
FROM vehicle_metrics
WHERE km_totales > 0 AND costo_mantenimiento_total > 0
GROUP BY vehicle_type
ORDER BY costo_por_km DESC;

-- Query 10: Ranking de conductores por eficiencia usando Window Functions
-- Problema de negocio: Identificar top performers para incentivos
WITH conductor_metricas AS (
    SELECT 
        d.driver_id,
        d.first_name || ' ' || d.last_name as nombre,
        COUNT(DISTINCT t.trip_id) as viajes,
        COUNT(DISTINCT del.delivery_id) as entregas,
        AVG(t.fuel_consumed_liters / NULLIF(r.distance_km, 0)) * 100 as consumo_100km,
        COUNT(CASE WHEN del.delivered_datetime <= del.scheduled_datetime THEN 1 END)::NUMERIC / 
            NULLIF(COUNT(del.delivery_id), 0) * 100 as puntualidad_pct
    FROM drivers d
    JOIN trips t ON d.driver_id = t.driver_id
    JOIN routes r ON t.route_id = r.route_id
    LEFT JOIN deliveries del ON t.trip_id = del.trip_id
    WHERE t.departure_datetime >= CURRENT_DATE - INTERVAL '3 months'
    GROUP BY d.driver_id, d.first_name, d.last_name
    HAVING COUNT(DISTINCT t.trip_id) >= 20
)
SELECT 
    nombre,
    viajes,
    entregas,
    ROUND(consumo_100km, 2) as consumo_100km,
    ROUND(puntualidad_pct, 2) as puntualidad_pct,
    RANK() OVER (ORDER BY puntualidad_pct DESC) as rank_puntualidad,
    RANK() OVER (ORDER BY consumo_100km ASC) as rank_eficiencia,
    RANK() OVER (ORDER BY entregas DESC) as rank_productividad,
    (RANK() OVER (ORDER BY puntualidad_pct DESC) + 
     RANK() OVER (ORDER BY consumo_100km ASC) + 
     RANK() OVER (ORDER BY entregas DESC)) / 3.0 as score_promedio
FROM conductor_metricas
ORDER BY score_promedio ASC
LIMIT 20;

-- Query 11: Análisis de tendencia de viajes con LAG y LEAD
-- Problema de negocio: Proyectar necesidades futuras basadas en tendencias
WITH viajes_mensuales AS (
    SELECT 
        DATE_TRUNC('month', departure_datetime) as mes,
        COUNT(*) as total_viajes,
        SUM(total_weight_kg) as peso_total,
        AVG(fuel_consumed_liters) as combustible_promedio
    FROM trips
    WHERE status = 'completed'
    GROUP BY DATE_TRUNC('month', departure_datetime)
)
SELECT 
    TO_CHAR(mes, 'YYYY-MM') as periodo,
    total_viajes,
    LAG(total_viajes, 1) OVER (ORDER BY mes) as viajes_mes_anterior,
    LEAD(total_viajes, 1) OVER (ORDER BY mes) as viajes_mes_siguiente,
    total_viajes - LAG(total_viajes, 1) OVER (ORDER BY mes) as cambio_absoluto,
    ROUND((total_viajes - LAG(total_viajes, 1) OVER (ORDER BY mes))::NUMERIC / 
          NULLIF(LAG(total_viajes, 1) OVER (ORDER BY mes), 0) * 100, 2) as cambio_porcentual,
    ROUND(peso_total / 1000, 2) as toneladas_transportadas,
    ROUND(combustible_promedio, 2) as combustible_promedio_viaje,
    AVG(total_viajes) OVER (ORDER BY mes ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as promedio_movil_3m
FROM viajes_mensuales
ORDER BY mes DESC
LIMIT 12;

-- Query 12: Pivot de entregas por hora y día de la semana
-- Problema de negocio: Optimizar horarios de operación y personal
WITH entregas_por_hora_dia AS (
    SELECT 
        EXTRACT(DOW FROM scheduled_datetime) as dia_semana,
        EXTRACT(HOUR FROM scheduled_datetime) as hora,
        COUNT(*) as cantidad_entregas
    FROM deliveries
    WHERE scheduled_datetime >= CURRENT_DATE - INTERVAL '60 days'
    GROUP BY EXTRACT(DOW FROM scheduled_datetime), EXTRACT(HOUR FROM scheduled_datetime)
)
SELECT 
    hora,
    SUM(CASE WHEN dia_semana = 0 THEN cantidad_entregas ELSE 0 END) as domingo,
    SUM(CASE WHEN dia_semana = 1 THEN cantidad_entregas ELSE 0 END) as lunes,
    SUM(CASE WHEN dia_semana = 2 THEN cantidad_entregas ELSE 0 END) as martes,
    SUM(CASE WHEN dia_semana = 3 THEN cantidad_entregas ELSE 0 END) as miercoles,
    SUM(CASE WHEN dia_semana = 4 THEN cantidad_entregas ELSE 0 END) as jueves,
    SUM(CASE WHEN dia_semana = 5 THEN cantidad_entregas ELSE 0 END) as viernes,
    SUM(CASE WHEN dia_semana = 6 THEN cantidad_entregas ELSE 0 END) as sabado,
    SUM(cantidad_entregas) as total_semana
FROM entregas_por_hora_dia
WHERE hora BETWEEN 6 AND 22
GROUP BY hora
ORDER BY hora;


--Extra querys
--:Ranking de eficiencia operativa y cumplimiento por ruta y tipo de vehículo

--Evalúa ocupación de carga, consumo cada 100 km, retraso promedio y tasa de entregas a tiempo (OTIF), generando un ranking por ruta.
WITH trip_deliveries_summary AS (
    SELECT 
        trip_id,
        COUNT(delivery_id) AS total_packages,
        SUM(package_weight_kg) AS total_delivered_weight_kg,
        COUNT(delivery_id) FILTER (
            WHERE delivered_datetime <= scheduled_datetime 
              AND LOWER(TRIM(delivery_status)) = 'delivered'
        ) AS on_time_deliveries
    FROM deliveries
    GROUP BY trip_id
),
route_vehicle_metrics AS (
    SELECT 
        r.route_code,
        r.origin_city || ' -> ' || r.destination_city AS route_name,
        v.vehicle_type,
        COUNT(t.trip_id) AS total_trips,
        -- Capacidad utilizada promedio (%)
        ROUND(AVG(t.total_weight_kg / NULLIF(v.capacity_kg, 0)) * 100, 2) AS avg_capacity_utilization_pct,
        -- Consumo promedio cada 100 km
        ROUND(AVG(t.fuel_consumed_liters / NULLIF(r.distance_km, 0)) * 100, 2) AS liters_per_100km,
        -- Desviación promedio entre duración real y estimada (en horas)
        ROUND(
            AVG(
                (EXTRACT(EPOCH FROM (t.arrival_datetime - t.departure_datetime)) / 3600.0) 
                - r.estimated_duration_hours
            )::numeric, 
        2) AS avg_delay_hours,
        -- Tasa de entregas a tiempo (%)
        ROUND(
            (SUM(tds.on_time_deliveries)::numeric / NULLIF(SUM(tds.total_packages), 0)) * 100, 
        2) AS on_time_delivery_rate_pct
    FROM trips t
    INNER JOIN routes r ON t.route_id = r.route_id
    INNER JOIN vehicles v ON t.vehicle_id = v.vehicle_id
    LEFT JOIN trip_deliveries_summary tds ON t.trip_id = tds.trip_id
    WHERE LOWER(TRIM(t.status)) = 'completed'
    GROUP BY r.route_code, route_name, v.vehicle_type
)
SELECT 
    route_code,
    route_name,
    vehicle_type,
    total_trips,
    avg_capacity_utilization_pct,
    liters_per_100km,
    avg_delay_hours,
    on_time_delivery_rate_pct,
    DENSE_RANK() OVER (
        PARTITION BY route_code 
        ORDER BY on_time_delivery_rate_pct DESC NULLS LAST, liters_per_100km ASC NULLS LAST
    ) AS efficiency_rank_in_route
FROM route_vehicle_metrics
ORDER BY route_code, efficiency_rank_in_route;


--Análisis de costos de mantenimiento acumulados, frecuencia y costo por kilómetro

--Cruza vehicles, maintenance y trips usando LAG() para calcular los días entre servicios consecutivos,
-- el costo de mantenimiento por kilómetro y el peso de cada unidad sobre el gasto total de la flota.
WITH vehicle_km AS (
    SELECT 
        t.vehicle_id,
        COUNT(t.trip_id) AS completed_trips,
        SUM(r.distance_km) AS total_km_driven
    FROM trips t
    INNER JOIN routes r ON t.route_id = r.route_id
    WHERE LOWER(TRIM(t.status)) = 'completed'
    GROUP BY t.vehicle_id
),
maintenance_intervals AS (
    SELECT 
        m.vehicle_id,
        m.maintenance_id,
        m.maintenance_date,
        m.maintenance_type,
        m.cost,
        -- En PostgreSQL restar dos columnas DATE devuelve directamente el entero de días
        (m.maintenance_date - LAG(m.maintenance_date) OVER (
            PARTITION BY m.vehicle_id ORDER BY m.maintenance_date
        )) AS days_since_last_maintenance,
        SUM(m.cost) OVER (PARTITION BY m.vehicle_id) AS total_vehicle_maintenance_cost,
        COUNT(m.maintenance_id) OVER (PARTITION BY m.vehicle_id) AS total_maintenance_events
    FROM maintenance m
)
SELECT DISTINCT
    v.license_plate,
    v.vehicle_type,
    v.status AS current_vehicle_status,
    COALESCE(vk.completed_trips, 0) AS completed_trips,
    COALESCE(vk.total_km_driven, 0) AS total_km_driven,
    mi.total_maintenance_events,
    mi.total_vehicle_maintenance_cost,
    -- Promedio de días entre mantenimientos
    ROUND(
        AVG(mi.days_since_last_maintenance) OVER (PARTITION BY v.vehicle_id), 
    1) AS avg_days_between_services,
    -- Costo de mantenimiento por kilómetro recorrido
    ROUND(
        (mi.total_vehicle_maintenance_cost / NULLIF(vk.total_km_driven, 0))::numeric, 
    2) AS maintenance_cost_per_km,
    -- Porcentaje sobre el gasto total de toda la flota
    ROUND(
        ((mi.total_vehicle_maintenance_cost / NULLIF(SUM(mi.cost) OVER (), 0)) * 100)::numeric, 
    2) AS pct_of_total_fleet_maintenance_cost
FROM vehicles v
INNER JOIN maintenance_intervals mi ON v.vehicle_id = mi.vehicle_id
LEFT JOIN vehicle_km vk ON v.vehicle_id = vk.vehicle_id
ORDER BY maintenance_cost_per_km DESC NULLS LAST;
