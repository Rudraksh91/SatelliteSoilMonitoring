TERRA-CORE AgriSat  -  pendrive kit
===================================

Plug the pendrive in, open it, open the folder  TERRA-CORE_AgriSat , and double-click (or run) the START_HERE file for your computer.
A small window asks: INSTALL  or  RUN THE DEMO.

  Raspberry Pi / Linux : open a terminal and type
                           bash /media/$USER/<pendrive name>/TERRA-CORE_AgriSat/START_HERE_RaspberryPi_or_Linux.sh
                         (pendrives are mounted without the "run" permission, so the word "bash" is needed;
                          the file manager's double-click may not work for the same reason)
  Windows              : double-click  START_HERE_Windows.bat
  Mac                  : double-click  START_HERE_Mac.command   (or:  bash START_HERE_Mac.command)

WHAT THE TWO CHOICES DO
  Run the demo : opens the TERRA-CORE AgriSat dashboard in your browser, from the pendrive. It works without internet
                 (a saved snapshot of the data, dated in the corner of the screen). With internet, live weather and
                 maps appear too. Nothing is installed or changed on the computer.
  Install      : ONLY on a Raspberry Pi. Installs the irrigation gateway: a service that starts at boot, closes the valve
                 on any fault, checks the daily decision, and updates itself with signed updates only.
                 Needs internet and the Pi's password. On any other computer the choice is refused.

AFTER INSTALLING ON THE PI
  * The installer prints a COMMAND KEY. Keep it secret; type the same key into the dashboard's CMD KEY button.
  * The Pi starts in MANUAL mode. Turn AUTO on only after the valve, flow and zone values are measured and entered.
  * Commands:  sudo agrisat status | logs | key | auto on|off | update | uninstall

HONEST LIMITS
  * Windows and macOS do not allow a pendrive to start a program by itself when it is inserted (it is a security rule),
    and a fresh Raspberry Pi shows only its normal "open folder" prompt. So there is one double-click / one command.
  * The Windows launcher was written but not tested on a real Windows PC. If it fails, open  demo\index.html  directly,
    or run the demo on a Mac / Raspberry Pi.
  * The demo is a snapshot. The installed system's accuracy depends on the soil, flow and zone values you measure.

CHECK THE FILES
  SHA256SUMS lists a fingerprint of every file. On a Pi:  cd <pendrive>/TERRA-CORE_AgriSat && sha256sum -c SHA256SUMS
