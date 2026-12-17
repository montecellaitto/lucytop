# memory-by-app

Adds up the memory of every running process by app, largest first. Use it when the machine is slow or short of memory
and you want to know which app to close. Read-only. Helper processes count towards the app that contains them.

    python3 lucytop.py --tool memory-by-app
    python3 lucytop.py --tool memory-by-app top=5
    python3 lucytop.py --tool memory-by-app processes=yes

It counts memory in RAM now: compressed and swapped memory is left out, and memory shared between processes is counted
once for each, so totals can be too high.
