"""The sorting itself: from the pictures of two cameras to a puff of air at the right bean.

geometry   where cameras, fall path and nozzles are
vision     finds the beans in one picture
tracker    follows every bean through the pictures of both cameras
core       decides about every bean and fires the valves
calibrate  the machine measures itself
beans      bean profiles: what one coffee looks like
pictures   photos of the beans that were blown out
questions  what the machine asks its owner to do
machine    the real machine: Pico and cameras
twin       a virtual machine, for tests
pretend    the virtual machine in real time, for the control page on a PC
trial      a whole calibration on a virtual machine
"""
