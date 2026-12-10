"""The traen plugin's server side: ``/mcp`` for the athlete's own Claude.

``server`` is the MCP endpoint — the tool registry and nothing else — and ``oauth`` the
sign-in in front of it. The plugin itself, which Claude installs from this repository's
marketplace, is ``plugins/traen/`` (``.claude-plugin/marketplace.json``): it holds the
server's URL and two skills, ``athlete-notes`` and ``training-evidence``, which no code here reads.
"""
