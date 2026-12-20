# Architecture decision records

Each record explains one choice that is hard to reverse, surprising without context, or a real trade-off.

| ADR | Decision |
| --- | --- |
| [0001](0001-zero-build-public-demo.md) | The public demo stays zero-build, on pre-computed synthetic JSON that passes the leak check. |
| [0002](0002-graph-store-boundary.md) | The graph lives in Relate 1.4, queried in Cypher, behind one storage module. |

To add a record, copy the shape of an existing one and give it the next free number. Never delete a record; mark it superseded instead.
