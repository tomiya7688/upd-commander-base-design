# Dependency Direction

This diagram shows the first dependency boundary covered by a focused regression test. The normative rules are in [Dependency Rules](../specification/dependency-rules.md).

```mermaid
flowchart LR
    UI[UI Layer] --> Process[Process Layer]
    Process --> Data[Data Layer]
    UI -. "forbidden: UPD101" .-> Data
```

UI must send data requests through Process. A direct UI-to-Data reference violates the layer boundary even when it is only an import or fully qualified type reference. The C# checker regression test `UiMustNotDependOnData` verifies this case and expects `UPD101` on the UI source file.

This diagram covers one tested direction. The specification also prohibits Data-to-UI dependencies and defines other role and Common/Shared boundaries.

