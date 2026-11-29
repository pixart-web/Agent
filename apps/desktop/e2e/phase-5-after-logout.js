async function disableTwoFactor(panel, code) {
  const inPanel = (text) =>
    [...panel.querySelectorAll('label')]
      .find((item) => item.textContent.trim().startsWith(text))
      ?.querySelector('input');
  // Open the form only if it is not open already (it stays open after a refusal).
  if (!inPanel('Palavra-passe atual')) {
    (
      await waitFor(
        () =>
          [...panel.querySelectorAll('button[type=button]')].find(
            (button) => button.textContent.trim() === 'Desativar',
          ),
        'disable action',
      )
    ).click();
  }
  setValue(
    await waitFor(() => inPanel('Palavra-passe atual'), 'panel password'),
    K.password,
  );
  setValue(await waitFor(() => inPanel('Código da app'), 'panel code'), code);
  (
    await waitFor(
      () =>
        [...panel.querySelectorAll('button[type=submit]')].find(
          (button) => !button.disabled,
        ),
      'disable button',
    )
  ).click();
}

phase('after-logout', async () => {
  await step('relaunch after logout requires sign-in', () => atPath('/login'));
  await step('sign-in asks for the second factor', async () => {
    await fill('Email', K.email);
    await fill('Palavra-passe', K.password);
    await click('Entrar');
    await seeText('Confirma que és tu', 20000);
  });
  await step(
    'authenticator code completes sign-in (tokens kept by the shell)',
    async () => {
      // The enrolment used the then-current step; the next step is always accepted.
      await fill('Código', totp(K.mfaSecret, 1));
      await click('Confirmar');
      await atPath('/dashboard', 20000);
    },
  );
  await step(
    'two-factor cannot be disabled while the workspace requires it',
    async () => {
      await go('/dashboard/settings/');
      const panel = await waitFor(
        () => document.querySelector('.mfa-settings'),
        'two-factor panel',
      );
      await disableTwoFactor(panel, K.mfaRecovery);
      await seeText('não a podes desativar', 20000);
    },
  );
  await step('stop requiring two-factor, then disable it', async () => {
    const security = await waitFor(
      () => document.querySelector('.workspace-security'),
      'workspace security panel',
    );
    const toggle = security.querySelector('input[type=checkbox]');
    if (toggle.checked) toggle.click();
    [...security.querySelectorAll('button[type=submit]')]
      .find((button) => !button.disabled)
      .click();
    await seeText('Política de segurança guardada', 20000);
    await go('/dashboard/settings/');
    const panel = await waitFor(
      () => document.querySelector('.mfa-settings'),
      'two-factor panel',
    );
    // The refused attempt consumed nothing, so the same recovery code still works.
    await disableTwoFactor(panel, K.mfaRecovery);
    await seeText('Verificação em dois passos desativada', 20000);
  });
  await step('log out again', async () => {
    await click('Terminar sessão');
    await atPath('/login');
  });
});
