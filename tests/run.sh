#!/bin/sh
# Runs the test files side by side.
cd "$(dirname "$0")/.." || exit 1
python3 -W ignore -m unittest tests/test_compat.py & compat=$!
python3 -W ignore -m unittest tests/test_echo.py & echo=$!
python3 -W ignore -m unittest tests/test_edition.py & edition=$!
python3 -W ignore -m unittest tests/test_formerly.py & formerly=$!
python3 -W ignore -m unittest tests/test_headphones.py & headphones=$!
python3 -W ignore -m unittest tests/test_link.py & link=$!
python3 -W ignore -m unittest tests/test_lists.py & lists=$!
python3 -W ignore -m unittest tests/test_meetings.py & meetings=$!
python3 -W ignore -m unittest tests/test_messages.py & messages=$!
python3 -W ignore -m unittest tests/test_ofono.py & ofono=$!
python3 -W ignore -m unittest tests/test_players.py & players=$!
python3 -W ignore -m unittest tests/test_recorder.py & recorder=$!
python3 -W ignore -m unittest tests/test_recording.py & recording=$!
python3 -W ignore -m unittest tests/test_report.py & report=$!
python3 -W ignore -m unittest tests/test_sound_problems.py & problems=$!
python3 -W ignore -m unittest tests/test_sounds.py & sounds=$!
python3 -W ignore -m unittest tests/test_support.py & support=$!
python3 -W ignore -m unittest tests/test_tray.py & tray=$!
python3 -W ignore -m unittest tests/test_deskring.py; result=$?
wait $support || result=1
wait $sounds || result=1
wait $problems || result=1
wait $report || result=1
wait $tray || result=1
wait $compat || result=1
wait $echo || result=1
wait $edition || result=1
wait $formerly || result=1
wait $headphones || result=1
wait $link || result=1
wait $lists || result=1
wait $ofono || result=1
wait $players || result=1
wait $meetings || result=1
wait $messages || result=1
wait $recorder || result=1
wait $recording || result=1
exit $result
