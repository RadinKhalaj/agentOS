# The community's list

Teams, agents and settings that people share. Everyone with AgentOS sees them with `agentos community`, or in the window under
Dashboard, Library.

## Add yours

```bash
agentos community share "Name of your pack"
```

It opens GitHub with your file filled in. Press "Propose changes" there and GitHub makes a pull request. It is on the list once
that has been accepted.

A pack is one `.toml` file in this folder. [`agentos/packs.py`](../agentos/packs.py) describes what can be in it. Every one needs a
`name` and an `about`. It can't have keys or passwords in it, can't change what agents are allowed to do, and whatever commands it
brings are shown to people before they add it.

To check a file yourself:

```bash
python -m agentos.packs community
```
