// Jenkins CI/CD Pipeline for Automated Infrastructure and Application Health Dashboard
// Designed for Jenkins running on Windows 10/11 with Docker Desktop and Python installed.

pipeline {
    agent any

    environment {
        APP_IMAGE = "devops-health-dashboard:latest"
        HEALTH_URL = "http://localhost:5001/health"
        VENV_DIR = ".venv"
        COMPOSE_PROJECT_NAME = "devops-health-dashboard"
    }

    stages {
        stage('1. Checkout Source Code') {
            steps {
                echo 'Checking out source code from GitHub repository...'
                checkout scm
            }
        }

        stage('2. Validate Docker Compose Config') {
            steps {
                echo 'Validating docker-compose.yml syntax and service configuration...'
                bat 'docker-compose config -q'
            }
        }

        stage('3. Install Dependencies') {
            steps {
                echo 'Setting up Python virtual environment and installing dependencies...'
                bat '''
                    if not exist "%VENV_DIR%" (
                        python -m venv "%VENV_DIR%"
                    )
                    "%VENV_DIR%\\Scripts\\python.exe" -m pip install --upgrade pip
                    "%VENV_DIR%\\Scripts\\python.exe" -m pip install -r app\\requirements.txt
                '''
            }
        }

        stage('4. Execute Automated Pytest Tests') {
            steps {
                echo 'Running Pytest automated test suite...'
                // Pipeline stops immediately if any test fails; deployment will not proceed.
                bat '"%VENV_DIR%\\Scripts\\python.exe" -m pytest app\\tests -v'
            }
        }

        stage('5. Build Docker Image') {
            steps {
                echo 'Building Flask application Docker image and verifying container tests...'
                bat 'docker-compose build flask-app'
                bat 'docker run --rm %APP_IMAGE% pytest -v'
            }
        }

        stage('6. Deploy via Docker Compose') {
            steps {
                echo 'Deploying full monitoring and application stack using Docker Compose...'
                bat 'docker-compose up -d --remove-orphans'
            }
        }

        stage('7. Verify Application Health') {
            steps {
                echo 'Verifying live Flask /health endpoint...'
                bat '''
                    powershell -NoProfile -Command ^
                    "$maxRetries = 10; $delay = 3; $healthy = $false; ^
                    for ($i = 1; $i -le $maxRetries; $i++) { ^
                        try { ^
                            $res = Invoke-RestMethod -Uri '%HEALTH_URL%' -TimeoutSec 5; ^
                            if ($res.status -eq 'Online' -and $res.health_status -eq 'healthy') { ^
                                Write-Host ('Health check passed on attempt ' + $i + ': ' + ($res | ConvertTo-Json -Compress)); ^
                                $healthy = $true; break ^
                            } ^
                        } catch { ^
                            Write-Host ('Attempt ' + $i + ' waiting for service...') ^
                        } ^
                        Start-Sleep -Seconds $delay ^
                    } ^
                    if (-not $healthy) { Write-Error 'Application health verification failed!'; exit 1 }"
                '''
            }
        }

        stage('8. Report Pipeline Status') {
            steps {
                echo '''
                ============================================================
                PIPELINE DEPLOYMENT SUMMARY
                - Flask Dashboard:  http://localhost:5001
                - Health Endpoint:  http://localhost:5001/health
                - Metrics Endpoint: http://localhost:5001/metrics
                - Prometheus UI:    http://localhost:9090
                - Grafana UI:       http://localhost:3000 (admin / admin)
                - cAdvisor UI:      http://localhost:8082
                ============================================================
                '''
            }
        }
    }

    post {
        success {
            echo "SUCCESS: Automated Infrastructure & Application Health Dashboard built, tested, and deployed successfully (Build #${env.BUILD_NUMBER})."
        }
        failure {
            echo "FAILURE: Pipeline Build #${env.BUILD_NUMBER} failed. Check stage logs above. Deployment was halted or verification failed."
        }
        always {
            echo "Pipeline execution finished for Build #${env.BUILD_NUMBER}."
        }
    }
}
