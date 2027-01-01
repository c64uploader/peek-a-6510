"""Commodore 64 development from Python. Import the part you need:

    from peek6510 import vice    # run, inspect and debug programs in VICE; standard library only
    from peek6510 import sound   # SID dumps to sound, measurements and note tables
    from peek6510 import music   # SID music as text, to learn from and to compose
    from peek6510 import speech  # English text, spoken or sung by the SID
    from peek6510 import image   # PNG and JPEG to C64 bitmaps

Load it in a pysess session, which needs no installation:

    pysess.import_file("<skill-dir>/scripts/peek6510")

`sound` and `image` need packages. In pysess they are installed on first use, into the
shared venv "peek-a-6510"; elsewhere use `pip install "peek-a-6510[sound,image]"`.
The default sound engine is optional too, extra `residfp`: other engines work without it.
"""
