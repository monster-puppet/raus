"""The connection program: who may reach the machine from outside, and what they may do with it.

store     the small database that remembers everything
rules     checks every message from outside before anything is done with it
keys      the machine's own keys, the codes for connecting, and the rights
who       who is asking: the owner, an app at home or a service on the internet
sorting   the few things that can be asked of the sorting program
events    what happens at the machine, as a numbered row of events
core      the API itself: the same requests and rights for every app and service
watch     turns what the sorting program does into events and results
gate      connecting something new: always started and approved on the machine
link      the way out: the machine calls the services that the owner has approved
update    looks for new software and installs it
panel     the Connections part of the control page
door      the door at home: phones and apps come in here, over https
program   puts all of it together and keeps it running
"""
