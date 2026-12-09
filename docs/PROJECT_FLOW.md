# Project flow

1. `main.py` imports `app` from the `app` package.
2. Lifespan starts watched-folder + job-queue workers.
3. Middleware stack: observability → auth access → CSRF → security headers → rate limit → CORS.
4. `create_api_router` mounts domain routers from `app/api/v1`.
5. Controllers/facades call services; services use repositories + AI/processing modules.
6. SQL Server access goes through `app.database.connection.connect`.
