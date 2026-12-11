# mdoffice showcase

Markdown in, **native Office** out. Every diagram below is made of editable shapes and
connectors, coloured with the *theme* of the document: change the theme in Word or
PowerPoint and the diagrams follow.

> **Notes:** Speaker notes are blockquotes that start with “Notes”. They go to the notes
> pane in PowerPoint and stay as quotes in Word.

# A flowchart

```mermaid
flowchart LR
    A([Markdown]) --> B{Mermaid block?}
    B -->|yes| C[Native shapes]
    B -.->|no| D[Pandoc]
    C --> E((Office))
    D --> E
```

# A sequence diagram

```mermaid
sequenceDiagram
    autonumber
    actor U as Author
    participant M as mdoffice
    participant P as Pandoc
    participant O as Office
    U->>+M: build slides.md
    M->>M: parse Mermaid
    M->>+P: AST without diagrams
    P-->>-M: pptx
    Note over M: native shapes, theme colours
    M-->>-U: slides.pptx
    U->>O: open, change theme
    O-->>U: diagrams repainted
```

# A git graph

```mermaid
gitGraph
    commit id: "init"
    branch feature
    checkout feature
    commit id: "parser"
    commit id: "layout" tag: "v0.1-rc"
    checkout main
    commit id: "docs"
    merge feature tag: "v0.1"
    commit id: "release" type: HIGHLIGHT
```

# Tables and code

| Diagram | Word | PowerPoint | Editable |
|---|---|---|---|
| flowchart | canvas | group | yes |
| sequenceDiagram | canvas | group | yes |
| gitGraph | canvas | group | yes |

```python
from mermaid_ooxml import Theme, build_scene, SLIDE, to_svg

theme = Theme.load("brand.potx")
scene = build_scene(open("flow.mmd").read(), SLIDE, theme)
open("flow.svg", "w").write(to_svg(scene, theme))
```
