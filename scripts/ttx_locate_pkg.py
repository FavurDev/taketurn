"""Throwaway: locate an installed package dir and list its .py files."""

import importlib.util
import sys

name = sys.argv[1]
spec = importlib.util.find_spec(name)
print("SPEC:", spec.origin if spec else None)
sub = spec.submodule_search_locations if spec else None
print("SUB:", list(sub) if sub else None)
