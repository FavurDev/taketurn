"""Throwaway env probe for R4 (not a product utility)."""
try:
    import anyio
    print("anyio:", anyio.__version__ if hasattr(anyio, "__version__") else "present")
except Exception as e:
    print("anyio MISSING:", e)
try:
    import mcp
    print("mcp present")
except Exception as e:
    print("mcp MISSING:", e)
