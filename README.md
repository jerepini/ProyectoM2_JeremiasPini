
End-to-End Data Engineering & Warehousing Pipeline: PostgreSQL to Snowflake


Project Overview

This project demonstrates a complete ETL (Extract, Transform, Load) and Data Warehousing workflow built
for a logistics and fleet management domain (FleetLogix).
The solution covers the entire data lifecycle: designing a normalized relational transactional database (OLTP) in PostgreSQL, 
generating synthetic operational data with Python (Faker), designing a dimensional Star Schema Data Warehouse (OLAP) in
Snowflake, and building an automated Python pipeline to extract, transform, and load the data for analytical reporting.

Architecture & Workflow

1. Transactional Database Modeling (PostgreSQL):
	• Created a normalized relational schema (CORE) comprising core operational entities: vehicles, drivers, routes, trips, deliveries, and maintenance.
	• Enforced data integrity using Primary Keys, Foreign Keys, constraints, and indexing.
2. Synthetic Data Generation (Python):
	• Built automated scripts using Faker, Pandas, and psycopg2 to generate realistic, referentially intact datasets simulating daily fleet operations and populate the PostgreSQL database.
3. Cloud Data Warehouse Design (Snowflake):
	• Architected a dimensional Star Schema optimized for analytical queries, separating business metrics into Fact Tables and descriptive attributes into Dimension Tables (including automated generation of dim_date and dim_time).
4. ETL Migration Pipeline (Python):
	• Developed an automated extraction and loading pipeline connecting PostgreSQL to Snowflake (snowflake-connector-python), handling data type conversions, transformations, and schema mapping.
5. Analytical Queries & Views:
	• Implemented advanced SQL queries (using CTEs, window functions, and aggregations) and analytical views to evaluate route efficiency, driver performance, and delivery times.


Tech Stack

• Databases & Cloud: PostgreSQL, Snowflake Data Cloud
• Programming & ETL: Python 3.x (pandas, numpy, faker, psycopg2, snowflake-connector-python)
• SQL & Modeling: DDL/DML, Relational Modeling (3NF), Dimensional Modeling (Star Schema), Window Functions, Views
• Tools: Git, GitHub, DBeaver
