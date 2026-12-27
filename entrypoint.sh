#!/usr/bin/env bash
# Starts Shopizer in RESTgym: see /infrastructure/api/restgym-api.sh

source /infrastructure/api/restgym-api.sh

# Proxy script for authentication (see README.md)
RESTGYM_PROXY_SCRIPTS=(/api/scripts/auth.py)

# SMTP mock, as Shopizer would send emails through Gmail
restgym_start_service "SMTP mock" python3 /api/mocks/smtp-mock.py
restgym_wait_for_port "SMTP mock" 2525

# Shopizer reads its database and files from the working directory
cd /api/data

# /api/conf contains the configuration of the database and of the SMTP mock (see README.md)
restgym_run_api 8080 \
    java -javaagent:/infrastructure/jacoco/org.jacoco.agent-0.8.12-runtime.jar=includes=com.salesmanager.*,output=tcpserver,port=12345,address=127.0.0.1 \
        -Dfile.encoding=UTF-8 \
        -cp /api/app:/api/conf \
        org.springframework.boot.loader.JarLauncher
