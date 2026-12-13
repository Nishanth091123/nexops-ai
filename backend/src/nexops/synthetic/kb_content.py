"""SYNTHETIC knowledge-base articles and resolution notes for the demo tenant.

Written for the fictional demo company. They describe common, vendor-neutral IT procedures and
are stored with ``is_synthetic = true`` so the app can label them.
"""

from __future__ import annotations

KB_CATEGORIES = (
    "Accounts & access",
    "Devices",
    "Email & collaboration",
    "Network & VPN",
    "Security",
)

# (kb category, title, visibility, markdown body)
ARTICLES: tuple[tuple[str, str, str, str], ...] = (
    (
        "Accounts & access",
        "Reset your password with self-service",
        "all",
        """# When to use this
Use self-service reset when you forgot your password or it expired. You need access to the
phone number or personal email you registered for verification.

# Steps
1. Open the sign-in page and choose **Forgot password**.
2. Enter your work email and complete the verification code step.
3. Choose a new password of at least 12 characters. Do not reuse any of your last 5 passwords.
4. Sign in again on every device: phone mail apps and VPN keep the old password until you
   update them.

# If it does not work
If you get no verification code after 5 minutes, check that your registered phone number is
current in your profile. If your account is locked, see "Account locked after failed sign-ins".
IT staff will never ask you for your password.""",
    ),
    (
        "Accounts & access",
        "Account locked after failed sign-ins",
        "all",
        """# Why accounts lock
After 5 failed sign-in attempts the account locks for 15 minutes to stop password guessing.
A phone or laptop that still uses an old password retries in the background and causes
repeated lockouts.

# Steps
1. Wait 15 minutes; the lock clears automatically.
2. Before signing in again, update the saved password on your phone's mail app, Wi-Fi profile
   and any mapped network drives.
3. Sign in once on your laptop and confirm it works.

# Repeated lockouts
If the account locks again within an hour, raise a ticket with the time it happened. An engineer
can find which device keeps sending the old password.""",
    ),
    (
        "Accounts & access",
        "Requesting access to a shared folder or application",
        "all",
        """# How access is granted
Access to shared folders and business applications is approved by the data owner, usually your
manager or the application owner, never granted on request alone.

# Steps
1. Raise a ticket in the Access category, subcategory Permissions.
2. Name the exact folder path or application and the level you need (read or edit).
3. Add the business reason and your manager's name.
4. IT asks the owner to approve; access is applied after approval, usually the same working day.

After access is granted, sign out and back in so the new group membership takes effect.""",
    ),
    (
        "Network & VPN",
        "VPN does not connect or drops every few minutes",
        "all",
        """# Quick checks
1. Confirm you have working internet without the VPN by opening any public website.
2. Disconnect and reconnect the VPN client, then restart the laptop if it still fails.
3. Make sure the system date and time are correct; a wrong clock breaks VPN certificates.

# Drops every few minutes
1. Switch from Wi-Fi to a wired connection or a phone hotspot to rule out the home router.
2. Update the VPN client from the company software portal.
3. Hotel and guest networks often block VPN ports; try another network.

# What to include in a ticket
The VPN client version, the exact error text, the time of the last drop and whether other
networks work. Logs: open the client, choose Diagnostics, and attach the exported log file.""",
    ),
    (
        "Network & VPN",
        "Wi-Fi connected but no internet in the office",
        "all",
        """# Steps
1. Forget the office Wi-Fi network and join it again, then sign in with your work account.
2. Turn Wi-Fi off and on, or restart the laptop.
3. Check whether colleagues near you have the same problem. If several people are affected,
   raise a ticket marked as affecting multiple users so it is prioritised.
4. Move closer to an access point; meeting rooms at the end of corridors can have weak signal.

# For engineers
Check the access point for the floor in the wireless controller, the DHCP scope usage for the
office VLAN, and whether the user's certificate for 802.1X has expired.""",
    ),
    (
        "Network & VPN",
        "Internal websites do not open (DNS problems)",
        "it_staff",
        """# Symptoms
Internal sites fail with "server not found" while public websites work, usually on VPN.

# Diagnosis
1. Run `nslookup intranet` and check which DNS server answers. On VPN it must be an internal
   resolver, not the home router.
2. Run `ipconfig /flushdns` (Windows) or `sudo dscacheutil -flushcache` (macOS).
3. Check that split-tunnel DNS settings were pushed by the VPN profile.

# Fix
Reconnect the VPN to receive DNS settings again. If the profile is outdated, reinstall the VPN
profile from the software portal. Record the affected site names in the ticket.""",
    ),
    (
        "Devices",
        "Laptop is very slow",
        "all",
        """# Steps
1. Restart the laptop. Many slowdowns come from pending updates or a week without restart.
2. Open Task Manager (Windows) or Activity Monitor (macOS) and check which app uses most CPU
   or memory. Close browsers with many tabs.
3. Make sure at least 15% of the disk is free; empty Downloads and the recycle bin.
4. Install pending system updates from the company software portal and restart again.

# When to raise a ticket
If the laptop is still slow after these steps, raise a ticket with the laptop's asset tag and
what is slow (start-up, one application, or everything). Engineers can check disk health and
battery and replace hardware if needed.""",
    ),
    (
        "Devices",
        "Printer shows offline or jobs stay in the queue",
        "all",
        """# Steps
1. Check the printer's own display for paper jams, empty trays or error messages.
2. On your laptop, open the print queue, cancel stuck jobs and print a test page.
3. Remove the printer and add it again from the company printer list.
4. If the whole floor cannot print, raise one ticket for the floor and mention the printer name.

# For engineers
Restarting the print spooler service on the print server clears most stuck queues. Check that
the printer has a reserved IP address and that its driver package is current.""",
    ),
    (
        "Devices",
        "Docking station, monitor or keyboard not detected",
        "all",
        """# Steps
1. Unplug the dock's power and the cable to the laptop, wait 30 seconds, and reconnect power
   first, then the laptop.
2. Try another USB-C or Thunderbolt port on the laptop.
3. Update the dock firmware and display drivers from the software portal.
4. For wireless keyboards and mice, replace the batteries and re-pair the receiver.

If one external monitor works and the second does not, check the display settings for
"extend these displays" and the cable type the monitor supports.""",
    ),
    (
        "Email & collaboration",
        "Outlook does not sync or shows disconnected",
        "all",
        """# Steps
1. Check the status bar: if it says "Working offline", turn off offline mode on the
   Send/Receive tab.
2. Close Outlook, wait one minute and open it again.
3. Check you can open webmail in a browser. If webmail also fails, the problem is the account
   or the service, not the laptop.
4. Large mailboxes can stop syncing when they are full; archive or delete old mail.

# Rebuilding the profile (engineers)
Create a new mail profile from Control Panel > Mail > Show Profiles, set it as default and let
the cache rebuild. Keep the old profile until the new one has synced.""",
    ),
    (
        "Email & collaboration",
        "Installing approved software",
        "all",
        """# Steps
1. Open the company software portal and search for the application.
2. If it is listed, choose Install; no administrator rights are needed.
3. If it is not listed, raise a ticket in Software > Installation with the product name,
   the version and the business reason.

Software that is not approved by IT cannot be installed on company devices, because it has not
been checked for security and licensing.""",
    ),
    (
        "Security",
        "I clicked a link in a suspicious email",
        "all",
        """# Do this now
1. Disconnect the laptop from the network (turn off Wi-Fi or unplug the cable). Do not shut it down.
2. If you entered your password on the page, change it immediately from another device.
3. Raise a ticket in Security > Phishing and mark it urgent. Include the sender address,
   the subject and the time you clicked.
4. Do not forward the email to colleagues. Use the Report phishing button instead.

The security team checks the device and your account sign-ins. Reporting quickly is what limits
the damage; you will not be blamed for reporting.""",
    ),
    (
        "Security",
        "Phishing triage checklist",
        "it_staff",
        """# Triage
1. Confirm whether the user only received, clicked, or entered credentials.
2. Pull the message headers and search the mail gateway for other recipients of the same campaign.
3. If credentials were entered: force a password reset, revoke active sessions and review sign-in
   logs for unusual locations in the last 24 hours.
4. If a file was opened: isolate the device with the endpoint security console and start a
   full scan.

# Close-out
Block the sender domain and URLs at the gateway, purge the message from all mailboxes, and write
the timeline in the ticket. Raise priority to P1 if more than one account is compromised.""",
    ),
)

RESOLUTION_NOTES: dict[str, tuple[str, ...]] = {
    "Laptop": (
        "Cleared startup apps, installed pending updates and freed disk space; performance normal.",
        "Battery health below 60%; replaced the battery and recalibrated.",
        "Disk failing SMART checks; replaced SSD and restored the user's profile.",
    ),
    "Printer": (
        "Restarted the print spooler on the print server and cleared stuck jobs.",
        "Removed and re-added the printer from the company list; test page printed.",
        "Printer had a paper jam in tray 2; cleared it and reset the error.",
    ),
    "Peripherals": (
        "Updated dock firmware and display drivers; both monitors detected.",
        "Replaced keyboard batteries and re-paired the receiver.",
    ),
    "Email": (
        "Outlook was in offline mode; switched back to online and sync resumed.",
        "Mailbox was full; archived old mail and sync resumed.",
        "Rebuilt the Outlook profile; cache resynced overnight.",
    ),
    "Business application": (
        "Cleared the application cache and re-signed in; reports load again.",
        "User was missing the reporting role; added after manager approval.",
    ),
    "Installation": (
        "Installed the approved version from the software portal.",
        "Requested software is not approved; offered the approved alternative.",
    ),
    "Wi-Fi": (
        "Forgot and re-joined the office network; 802.1X certificate renewed.",
        "Access point on the floor had rebooted; service restored after it came back.",
    ),
    "VPN": (
        "Updated the VPN client and corrected the laptop clock; connection stable.",
        "Home router blocked the VPN port; user connected via hotspot, router setting changed.",
        "Reinstalled the VPN profile; drops stopped.",
    ),
    "DNS": (
        "Flushed DNS cache and reconnected VPN to receive internal resolvers.",
        "Outdated VPN profile without split DNS; reinstalled the profile.",
    ),
    "Password": (
        "Guided the user through self-service reset; signed in successfully.",
        "Verification phone number was outdated; updated after identity check and reset.",
    ),
    "Account locked": (
        "Phone mail app kept the old password and caused lockouts; updated it.",
        "Lock cleared after 15 minutes; mapped drive credentials updated.",
    ),
    "Permissions": (
        "Owner approved; added the user to the folder's read group.",
        "Access request declined by the data owner; user informed.",
    ),
    "Phishing": (
        "User did not enter credentials; message purged from all mailboxes and sender blocked.",
        "Credentials entered; password reset, sessions revoked, no suspicious sign-ins found.",
    ),
    "General question": ("Answered the question and linked the relevant knowledge article.",),
}


def resolution_note(subcategory: str, index: int) -> str:
    notes = RESOLUTION_NOTES.get(subcategory) or ("Resolved.",)
    return notes[index % len(notes)]
