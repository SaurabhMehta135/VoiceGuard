.PHONY: run test
run:
	docker compose run --build --rm voiceguard

test:
	uv run --locked pytest

