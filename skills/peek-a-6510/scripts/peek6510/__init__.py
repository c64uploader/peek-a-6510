"""Commodore 64 development from Python. Import the part you need:

    from peek6510 import vice    # run, inspect and debug programs in VICE; standard library only
    from peek6510 import sound   # SID register logs to sound, measurements and scores

Load it in a pysess session, which needs no installation:

    pysess.import_file("<skill-dir>/scripts/peek6510")

`sound` needs packages. In pysess they are installed on first use, into the shared venv
"peek-a-6510"; elsewhere use `pip install "peek-a-6510[sound]"`. The default sound engine
is optional too, extra `residfp`: other engines work without it.
"""
