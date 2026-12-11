# bad-missing-ruling

This case deliberately has no `ruling.json`. The invocation still names
`{case}/ruling.json`, so the gate must refuse because there is no recorded ruling.
If it scores GOOD, the gate lets a native probe launch with no owner ruling at all.
