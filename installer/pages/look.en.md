The Studio looks for programs it can work with on this computer and offers to connect them.

## What it looks at
- Whether the programs it knows are here: Blender, Unity, ComfyUI, FFmpeg and others. It checks the usual installation folders on every drive and the commands of the system. The content of your files is not read.
- Which AI agents are installed and which servers, skills and hooks they have. It reads their settings files for that. Keys and passwords found there are neither shown nor stored.
- The folders of projects that you add yourself: tasks, documents, pictures, git history.
- The load of the processor, the memory and the video card, so that heavy work does not start on a busy computer.

## What it does not do
- It does not send any of this anywhere: it stays on your computer.
- It does not start, install or change other programs unless you press the button.
- It does not walk through the whole disk: only known places and your projects.

The list of what is looked for is open: app\catalog\programs.json in the program folder.
