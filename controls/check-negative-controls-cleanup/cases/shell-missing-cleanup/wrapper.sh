#!/bin/sh
if [ ! -f "$2/BAD" ]; then echo 'TOY: clean'; exit 0; fi
work=$(mktemp -d) || exit 3
[ -d "$work" ] || exit 3
echo 'TOY: finding'
exit 1
