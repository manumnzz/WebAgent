.DEFAULT_GOAL := ayuda

.PHONY: ayuda formulario generar web reparar refinar coste test editable

ayuda formulario generar web reparar refinar coste test editable: ; @.venv/bin/python scripts/dev.py $@

.PHONY: studio
studio:
	PYTHONPATH=src .venv/bin/python -m studio
