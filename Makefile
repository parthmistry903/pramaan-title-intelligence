# Everyday commands; run them from CODEBASE/ (ARCHITECTURE §14).
.PHONY: up down seed reset test lint e2e loadtest snapshot video logs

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

snapshot: ## record the running stack's API answers for the static snapshot site (P9) into frontend/public/snapshot
	@# A one-off container from the api image beside the running stack (the worker prices the quotes). As this user,
	@# so the files it writes are yours; COMMIT names the code that computed them.
	mkdir -p frontend/public/snapshot
	docker compose run --rm --no-deps -T --user "$$(id -u)" --env COMMIT="$$(git rev-parse --short HEAD)" \
		--volume "$(CURDIR)/frontend/public/snapshot:/snapshot" api python -m app.data.snapshot /snapshot

video: ## record the demo video of the running stack with Playwright (P9); ffmpeg encodes it for the site and README
	cd frontend && npx playwright test --config playwright.video.config.ts
	@# MP4 (H.264) plays everywhere, phones included; the poster is a frame from the dossier; the README's GIF is the
	@# first half minute, smaller and silent like every GIF
	ffmpeg -y -loglevel error -i "$$(ls -t frontend/test-results/video/*/*.webm | head -1)" -c:v libx264 -crf 26 \
		-preset slow -pix_fmt yuv420p -movflags +faststart frontend/public/snapshot/demo.mp4
	ffmpeg -y -loglevel error -ss 24 -i frontend/public/snapshot/demo.mp4 -frames:v 1 -q:v 3 frontend/public/snapshot/demo.jpg
	ffmpeg -y -loglevel error -t 30 -i frontend/public/snapshot/demo.mp4 \
		-vf "fps=8,scale=880:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer" \
		docs/demo.gif

logs: ## follow the logs of every service
	docker compose logs --follow --tail=100
