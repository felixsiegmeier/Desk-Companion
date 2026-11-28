# Prompt examples

Templates, not live prompts. They sit in a subfolder on purpose: the loader in
`prompting.py` reads only `prompts/*.md`, so nothing here is picked up.

Copy a template next to `persona_base.md` and fill in your own people:

```sh
cp examples/child.example.md         prompts/<device>.md
cp examples/persona_child.example.md prompts/persona_<device>.md
cp examples/family.example.md        prompts/family.md
```

`<device>` is the device id from `include/secrets.h` (`DEVICE_ID`). The copies
are gitignored and stay on your machine.

## What goes where

| File | Purpose |
| --- | --- |
| `prompts/persona_base.md` | Shared character, speaking rules, limits. Tracked. |
| `prompts/persona_locked.md` | Rules the tone job may never change. Tracked. |
| `prompts/persona_<device>.md` | The robot's name and flavour for one child. |
| `prompts/<device>.md` | Child profile: age, interests, fixed appointments. |
| `prompts/family.md` | Curated family facts that outrank learned memory. |

Learned memory is separate and lives in `memory/`, also local.
