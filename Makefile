# Everyday commands; run them from CODEBASE/ (ARCHITECTURE §14).
.PHONY: up down seed reset test lint e2e loadtest logs

up: .env ## build and start every service, and wait until all are healthy
	@# --renew-anon-volumes: web's node_modules volume is refilled from the fresh image, so a dependency added to
	@# package.json is never missing from an older volume
	docker compose up --build --detach --wait --renew-anon-volumes

.env: ## first run only: start from the safe defaults
	cp .env.example .env

down: ## stop everything (the database volume is kept)
	docker compose down

seed: ## run the seed again (safe to repeat)
	docker compose run --rm seed

reset: ## wipe the database and boot again from the seed
	docker compose down --volumes
	$(MAKE) up

test: ## backend tests, inside the api container; the engines must keep at least 80% coverage
	docker compose exec api python -m pytest --cov=app/engines --cov-report=term-missing --cov-fail-under=80

lint: ## ruff for Python, ESLint and the TypeScript compiler for the frontend
	docker compose exec api ruff check .
	docker compose exec api ruff format --check .
	docker compose exec web npm run lint
	docker compose exec web npx tsc --noEmit

e2e: ## Playwright browser tests, run on this machine against the running stack
	@# Locally every request reaches the api from one address (web's), so clear the login rate-limit
	@# counters first; otherwise back-to-back runs would be refused with 429.
	docker compose exec redis sh -c 'redis-cli --scan --pattern "ratelimit:*" | xargs -r redis-cli del' > /dev/null
	cd frontend && npx playwright test

loadtest: ## k6 from its image on the Compose network: the map's viewport API at 100 users (NFR-1), then 50 clients paying one bayana at once (NFR-4, NFR-5)
	docker run --rm -i --network pramaan_default grafana/k6:2.4.0 run - < loadtest/viewport.js
	docker run --rm -i --network pramaan_default grafana/k6:2.4.0 run - < loadtest/ledger.js

logs: ## follow the logs of every service
	docker compose logs --follow --tail=100
