.DEFAULT_GOAL := help

PYTHON ?= python3
BACKEND_DIR ?= backend
VENV ?= $(BACKEND_DIR)/venv
VENV_BIN ?= $(abspath $(VENV))/bin
MANAGE ?= cd $(BACKEND_DIR) && $(VENV_BIN)/python manage.py
ENV_FILE ?= $(BACKEND_DIR)/.env
ENV_EXAMPLE ?= $(BACKEND_DIR)/.env.example
COMPOSE ?= docker compose --env-file $(ENV_FILE)

.PHONY: help venv install env db-start migrate makemigrations superuser run shell test \
	check check-deploy static lint audit schema migrations-check ci \
	up down down-v logs ps docker-test docker-shell docker-migrate

help: ## Show available targets (tools run via backend/venv/bin/ without activating venv)
	@echo "PharmStock Makefile (run from repo root; tools use $(VENV)/bin/ directly)"
	@echo ""
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

venv: ## Create the Python virtual environment at backend/venv
	$(PYTHON) -m venv $(VENV)

install: ## Install pinned Python dependencies into backend/venv
	$(VENV_BIN)/pip install -r $(BACKEND_DIR)/requirements.txt

env: ## Copy backend/.env.example to backend/.env if missing (never overwrites)
	@if [ -f "$(ENV_FILE)" ]; then \
		echo "$(ENV_FILE) already exists; leaving it untouched."; \
	else \
		cp "$(ENV_EXAMPLE)" "$(ENV_FILE)" && echo "Created $(ENV_FILE) from $(ENV_EXAMPLE)."; \
	fi

db-start: ## Start local PostgreSQL service (Linux/WSL)
	sudo service postgresql start

migrate: ## Apply Django database migrations
	$(MANAGE) migrate

makemigrations: ## Generate new Django migrations
	$(MANAGE) makemigrations

superuser: ## Create a Django superuser
	$(MANAGE) createsuperuser

run: ## Start the Django development server
	$(MANAGE) runserver

shell: ## Open the Django interactive shell
	$(MANAGE) shell

test: ## Run the Django test suite
	$(MANAGE) test --noinput

check: ## Run Django system checks
	$(MANAGE) check

check-deploy: ## Run Django deployment security checks
	$(MANAGE) check --deploy

static: ## Collect static files into backend/staticfiles/
	$(MANAGE) collectstatic --noinput

lint: ## Lint backend code with ruff
	$(VENV_BIN)/ruff check --config $(BACKEND_DIR)/ruff.toml $(BACKEND_DIR)/

audit: ## Audit pinned backend dependencies with pip-audit
	$(VENV_BIN)/pip-audit -r $(BACKEND_DIR)/requirements.txt

schema: ## Validate OpenAPI 3 schema with drf-spectacular
	$(MANAGE) spectacular --validate --fail-on-warn

migrations-check: ## Check for ungenerated model migrations
	$(MANAGE) makemigrations --check --dry-run

ci: lint audit check migrations-check schema test ## Run all CI checks locally in the same order as GitHub Actions

up: ## Build and start Docker Compose stack in the background
	$(COMPOSE) up --build -d

down: ## Stop and remove Docker Compose containers
	$(COMPOSE) down

down-v: ## WARNING: Stop containers and DELETE PostgreSQL and media volumes (prompts for confirmation)
	@read -r -p "This will stop containers and DELETE PostgreSQL and media volumes. Continue? [y/N] " ans; \
	if [ "$$ans" = "y" ] || [ "$$ans" = "Y" ]; then \
		$(COMPOSE) down -v; \
	else \
		echo "Aborted."; \
	fi

logs: ## Follow backend container logs
	$(COMPOSE) logs -f backend

ps: ## Show Docker Compose service status
	$(COMPOSE) ps

docker-test: ## Run the Django test suite inside the backend container
	$(COMPOSE) exec backend python manage.py test -v 2 --noinput

docker-shell: ## Open the Django shell inside the backend container
	$(COMPOSE) exec backend python manage.py shell

docker-migrate: ## Apply Django migrations inside the backend container
	$(COMPOSE) exec backend python manage.py migrate
