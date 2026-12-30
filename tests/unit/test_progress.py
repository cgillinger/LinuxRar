from day41.backends.rar.progress import ProgressParser

# Shaped like the output of RAR 7.30.
OUTPUT = (
    "\nCreating archive x.rar\n\n"
    "Adding    big                                       \b\b\b\b 24%\b\b\b\b\b  OK \n"
    "Adding    räk smörgås                               \b\b\b\b100%\b\b\b\b\b  OK \n"
    "Done\n"
)


def test_any_chunking() -> None:
    for size in (1, 7, len(OUTPUT)):
        parser = ProgressParser()
        updates = []
        for start in range(0, len(OUTPUT), size):
            updates += parser.feed(OUTPUT[start : start + size])
        assert parser.done == {"big", "räk smörgås"}
        assert (updates[-1].current, updates[-1].total_percent) == ("räk smörgås", 100)
        assert {u.total_percent for u in updates} <= {None, 24, 100}
        assert all(u.current in ("", "big", "räk smörgås") for u in updates)
