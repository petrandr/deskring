#!/bin/sh
# Runs the test files side by side.
cd "$(dirname "$0")/.." || exit 1
python3 -W ignore -m unittest tests/test_link.py & link=$!
python3 -W ignore -m unittest tests/test_lists.py & lists=$!
python3 -W ignore -m unittest tests/test_phonedesk.py; result=$?
wait $link || result=1
wait $lists || result=1
exit $result
