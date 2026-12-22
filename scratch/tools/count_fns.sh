#!/usr/bin/env bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== HEAD:tests/unit/test_import_guard.py ==="
git show HEAD:tests/unit/test_import_guard.py | grep -c '^def test_\|^    def test_'
git show HEAD:tests/unit/test_import_guard.py | grep -n '^def test_\|parametrize' | head
echo "=== HEAD:tests/unit/test_input_view.py ==="
git show HEAD:tests/unit/test_input_view.py | grep -c '^def test_\|^    def test_'
git show HEAD:tests/unit/test_input_view.py | grep -n 'parametrize' | head
