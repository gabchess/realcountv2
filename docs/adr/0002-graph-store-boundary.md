# The graph lives in Relate 1.4 behind one storage module

RealCount stores its graph in Relate 1.4 (relate-db 1.4.0) and queries it in Cypher. Only realcount/graph.py opens the Relate database and runs Cypher, so the rest of the package reaches the graph through that module. realcount/values.py imports only Relate's value types (Duration, Point, Temporal, Vector).

## Why

- Relate is embedded, so the synthetic demo runs from one file with no server to install.
- Keeping the engine import in one module means a change of storage engine touches that module rather than every caller.
- The graph model links each follower to shared features: avatar, creation week, follow wave, handle shape and bio template. LOOKS_LIKE edges join followers that share features from at least two families, and rings are biconnected blocks of at least five such accounts.
- Follower lists give no follower-to-follower follows, so grouping runs on look-alike and shared-feature links.

The cost: graph queries depend on one engine's Cypher dialect until another engine is added behind the same module.

## Evidence

- pyproject.toml pins relate-db 1.4.0.
- realcount/graph.py is the only module that opens the Relate database and runs Cypher, and it describes itself as the Relate storage boundary. realcount/values.py imports only Relate's value types.
- The bundled synthetic store holds 1,185 LOOKS_LIKE edges and 3 rings of 40, 25 and 15 accounts.
