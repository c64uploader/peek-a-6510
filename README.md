# Peek-a-6510

Peek-a-6510 is an agent skill and Python driver for building, running, inspecting, and debugging Commodore 64 software with VICE.

The distributable skill is in [`skills/peek-a-6510`](skills/peek-a-6510):

- [`SKILL.md`](skills/peek-a-6510/SKILL.md) contains the activation description and primary workflow.
- [`scripts/vice_driver/`](skills/peek-a-6510/scripts/vice_driver/) provides the VICE binary-monitor client.
- [`references/`](skills/peek-a-6510/references/) contains focused C64 hardware guidance.
- [`assets/examples/`](skills/peek-a-6510/assets/examples/) contains buildable 6502 assembly examples.
- [`tests/`](tests/) contains unit and integration tests.
- [`pyproject.toml`](pyproject.toml) configures Python development tooling.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
