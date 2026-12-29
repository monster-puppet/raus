"""What the machine does with the Raspberry Pi around it: Wi-Fi, switching off, and the touchscreen.

wifi     the tools of Raspberry Pi OS (nmcli and systemctl), and a pretend version for a PC
net      one Wi-Fi task at a time, in the background; the control page asks how far it is
door     the page a phone sees in the machine's own small Wi-Fi
screen   turns the touchscreen really off, and on again at a touch
codes    QR codes
"""
from .codes import qr, wifi_code
from .net import Net
from .screen import Screen
from .wifi import Trouble

__all__ = ['Net', 'Screen', 'Trouble', 'qr', 'wifi_code']
