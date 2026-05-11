#!/bin/bash
# Deployment script for tg_monitor on VDS server
# Usage: ./deploy.sh [setup|start|stop|update|clean]

set -e

PROJECT_NAME="tg_monitor"
COMPOSE_FILE="docker-compose.yml"
ENV_FILE="backend/.env"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

print_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_dependencies() {
    local missing_deps=()
    
    if ! command -v docker &> /dev/null; then
        missing_deps+=("docker")
    fi
    
    if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
        missing_deps+=("docker-compose")
    fi
    
    if [ ${#missing_deps[@]} -ne 0 ]; then
        print_error "Missing dependencies: ${missing_deps[*]}"
        print_info "Please install:"
        for dep in "${missing_deps[@]}"; do
            case $dep in
                docker)
                    echo "  Docker: https://docs.docker.com/engine/install/"
                    ;;
                docker-compose)
                    echo "  Docker Compose: https://docs.docker.com/compose/install/"
                    ;;
            esac
        done
        exit 1
    fi
    
    print_info "All dependencies are installed"
}

setup_environment() {
    print_info "Setting up environment..."
    
    # Check if .env file exists
    if [ ! -f "$ENV_FILE" ]; then
        print_warning "Environment file $ENV_FILE not found"
        if [ -f "$ENV_FILE.example" ]; then
            print_info "Copying from example file..."
            cp "$ENV_FILE.example" "$ENV_FILE"
            print_info "Please edit $ENV_FILE with your configuration"
        else
            print_error "No .env.example file found. Please create $ENV_FILE manually"
            exit 1
        fi
    else
        print_info "Environment file already exists"
    fi
    
    # Create necessary directories
    mkdir -p backend/sessions backend/data/avatars
    
    print_info "Environment setup complete"
}

start_services() {
    print_info "Starting services..."
    
    # Check if services are already running
    if docker-compose -p "$PROJECT_NAME" ps | grep -q "Up"; then
        print_warning "Services are already running. Restarting..."
        docker-compose -p "$PROJECT_NAME" down
    fi
    
    # Build and start services
    docker-compose -p "$PROJECT_NAME" up -d --build
    
    # Wait for services to be healthy
    print_info "Waiting for services to be ready..."
    sleep 10
    
    # Check service status
    if docker-compose -p "$PROJECT_NAME" ps | grep -q "Up"; then
        print_info "Services started successfully!"
        print_info "Backend API: http://localhost:8765"
        print_info "Frontend: http://localhost:5173"
        print_info "Redis: localhost:6379"
    else
        print_error "Some services failed to start"
        docker-compose -p "$PROJECT_NAME" logs
        exit 1
    fi
}

stop_services() {
    print_info "Stopping services..."
    docker-compose -p "$PROJECT_NAME" down
    print_info "Services stopped"
}

update_services() {
    print_info "Updating services..."
    
    # Pull latest changes (if using git)
    if [ -d ".git" ]; then
        print_info "Pulling latest changes from git..."
        git pull
    fi
    
    # Rebuild and restart
    docker-compose -p "$PROJECT_NAME" down
    docker-compose -p "$PROJECT_NAME" up -d --build
    
    print_info "Services updated"
}

clean_diagnostics() {
    print_info "Cleaning up diagnostic files..."
    
    # List of diagnostic files to remove
    diagnostic_files=(
        "backend/диагностика_tdata.py"
        "backend/проверка_прокси.py"
        "backend/diagnose_auth_key.py"
        "backend/confirm_diagnosis.py"
        "backend/investigate_discrepancy.py"
        "backend/simple_diagnostic.py"
        "backend/final_diagnosis.md"
        "backend/test_validation.py"
        "backend/debug_import.py"
        "backend/test_your_tdata.py"
        "backend/test_proxy.py"
    )
    
    for file in "${diagnostic_files[@]}"; do
        if [ -f "$file" ]; then
            rm "$file"
            print_info "Removed: $file"
        fi
    done
    
    print_info "Diagnostic files cleaned up"
}

show_status() {
    print_info "Service status:"
    docker-compose -p "$PROJECT_NAME" ps
    
    print_info "\nLogs (last 20 lines):"
    docker-compose -p "$PROJECT_NAME" logs --tail=20
}

show_help() {
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  setup     - Setup environment and dependencies"
    echo "  start     - Start all services"
    echo "  stop      - Stop all services"
    echo "  restart   - Restart all services"
    echo "  update    - Update and restart services"
    echo "  clean     - Clean up diagnostic files"
    echo "  status    - Show service status and logs"
    echo "  help      - Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0 setup   # First-time setup"
    echo "  $0 start   # Start services"
    echo "  $0 status  # Check status"
}

case "$1" in
    setup)
        check_dependencies
        setup_environment
        ;;
    start)
        check_dependencies
        start_services
        ;;
    stop)
        stop_services
        ;;
    restart)
        stop_services
        start_services
        ;;
    update)
        check_dependencies
        update_services
        ;;
    clean)
        clean_diagnostics
        ;;
    status)
        show_status
        ;;
    help|--help|-h)
        show_help
        ;;
    *)
        print_error "Unknown command: $1"
        echo ""
        show_help
        exit 1
        ;;
esac