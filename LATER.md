# Ideas for later

Nothing here is started until it is asked for.

1. **Set aside a free IP:** Mark an address on Free IPs as planned, with a note, so it isn't given out twice before the Excel list is updated.
2. **Edit the Excel list from the app:** The app only reads the list today. Agree first on a backup before each change, what happens when the file is open or syncing, and how to keep its formatting.
3. **Serial numbers of more equipment:** Test on real equipment which kinds give a serial number without a sign-in, then add the ones that do, and compare them with the SN column of the Excel list. To try:
   - Projectors with PJLink Class 2: the question `%2SNUM ?`. Class 1 and a password give nothing.
   - Extron: the command `99I`, where no password is set. On some models the factory password is the serial number, so treat it as private.
   - Biamp Tesira: `DEVICE get serialNumber`.
   - Crestron: whether its discovery answer on UDP 41794 holds one, besides the model and firmware.
   - Samsung displays: the display control port, 1515.
   - Cisco desk phones: their own web page.
   - Printers of more makers. The app asks them since 1.24.0, but only one HP was tried.
4. **Serial numbers in Compare with list:** Offer the serial number a scan found where the list has none, and point out one that differs from the list. Wait for the results of item 3.
