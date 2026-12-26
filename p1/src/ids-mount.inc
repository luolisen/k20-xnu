	/* Injected at build time into PID 1 of the RAM catalog image, after
	 * the original HAL mount. Retain Apple's absolute bundle location. */
	{
		const char *target = "/System/Library/PrivateFrameworks/IDS.framework/identityservicesd.app";
		const char *exe = "/System/Library/PrivateFrameworks/IDS.framework/identityservicesd.app/identityservicesd";
		struct stat before, after;
		int mounted = !flash_root_mode && !strcmp(base, "/redwood") &&
		    stat(in_image("/identityservicesd.app/identityservicesd"), &before) == 0 &&
		    (before.st_mode & S_IFMT) == S_IFREG && before.st_size == 12029312 &&
		    bind_dir(in_image("/identityservicesd.app"), target);
		int visible = mounted && stat(exe, &after) == 0 && after.st_size == before.st_size &&
		    (after.st_mode & (S_IFMT | 0777)) == (S_IFREG | 0755);
		printf("P1ids: stock bundle mount=%d executable=%d\n", mounted, visible);
		check(visible, "read-only 20F66 IDS app from RAM");
	}
