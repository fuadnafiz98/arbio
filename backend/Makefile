UV ?= uv
API_PORT ?= 4000
API_URL ?= http://127.0.0.1:$(API_PORT)/api/v1
SIM_ACTOR = {"role":"service","sub":"replay"}
SIM_ADVANCE ?= {"to_next_event":true}

.PHONY: dev migrate seed sync lock test lint sim-load sim-advance

dev: migrate
	$(UV) run --locked uvicorn app.main:app --reload --reload-dir app \
		--timeout-graceful-shutdown 5 --port $(API_PORT)

migrate:
	$(UV) run --locked alembic upgrade head

seed: migrate
	$(UV) run --locked python -m app.db.seed $(SEED_ARGS)

sync:
	$(UV) sync

lock:
	$(UV) lock

test:
	$(UV) run pytest -q

lint:
	$(UV) run ruff check . && $(UV) run ruff format --check .

sim-load:
	curl --fail-with-body -sS -X POST '$(API_URL)/sim/load' -H 'X-Dev-Actor: $(SIM_ACTOR)'

sim-advance:
	curl --fail-with-body -sS '$(API_URL)/sim/advance' -H 'X-Dev-Actor: $(SIM_ACTOR)' \
		-H 'Content-Type: application/json' --data '$(SIM_ADVANCE)'
