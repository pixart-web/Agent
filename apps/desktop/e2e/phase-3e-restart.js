phase('restart', async () => {
  // Session persistence across repeated restarts (and the renewal fix of 0.4.1): every
  // relaunch must restore the session from the Keychain and reopen the last screen.
  await step(
    `session and last screen restored after restart ${K.restart}`,
    () => atPath('/dashboard/crm', 20000),
  );
  await step(
    `API still answers with the restored session (${K.restart})`,
    async () => {
      await seeText('Ana Desktop', 20000);
    },
  );
});
