"""One-off corrections for archer_cost_tracker, checked by hand on 2026-12-13.
Each fix only applies if the cell still holds the old value, so anything
edited by hand since then is left alone."""

from check_prices import connect_to_sheet

LSA_ENGINE_ONLY = 'https://www.ebay.com/itm/920131724149'
LSA_NOTE = ('2026-12-13  switched to an engine-only listing (Ayden chose engine only): '
            '2011 CTS-V LSA pullout, 60k mi, no transmission, $13,000 plus $450 freight. '
            'Old link averaged engine plus transmission packages.')

# (sheet, [(cell, expected_old, new_value)])
FIXES = [
    ('Phase 2 - LSA Swap', [
        ('C5', 16964.29, 13000),
        ('F5', 'lsa-drivetrains', LSA_ENGINE_ONLY),
        ('E5', 'avg $16,964', LSA_NOTE),
    ]),
    ('Truck Mechanical', [
        ('C9', 16964.29, 13000),
        ('F9', 'lsa-drivetrains', LSA_ENGINE_ONLY),
        ('E9', 'avg $16,964', LSA_NOTE),
    ]),
]


def _matches(current, expected) -> bool:
    if isinstance(expected, (int, float)):
        try:
            return abs(float(str(current).replace('$', '').replace(',', '') or 0) - float(expected)) < 0.01
        except ValueError:
            return False
    return expected in str(current)


def main():
    ss = connect_to_sheet()
    for sheet_name, cells in FIXES:
        ws = ss.worksheet(sheet_name)
        for cell, expected, new in cells:
            current = ws.acell(cell, value_render_option='UNFORMATTED_VALUE').value
            if _matches(current, expected):
                ws.update_acell(cell, new)
                print(f'{sheet_name}!{cell}: {str(current)[:60]!r} -> {new!r}')
            else:
                print(f'{sheet_name}!{cell}: SKIPPED, now {str(current)[:60]!r}')


if __name__ == '__main__':
    main()
