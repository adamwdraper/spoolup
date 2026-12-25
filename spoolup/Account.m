// Local-only setup review, SSH host confirmation and Keychain access.
#import <AppKit/AppKit.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <Security/Security.h>
#import <sys/stat.h>
#import <unistd.h>

static NSAlert *panel(NSString *title, NSString *info) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = title;
    alert.informativeText = info;
    [NSApp activateIgnoringOtherApps:YES];
    return alert;
}

static BOOL authenticate(NSString *host) {
    LAContext *context = [LAContext new];
    __block BOOL done = NO, ok = NO;
    [context evaluatePolicy:LAPolicyDeviceOwnerAuthentication
            localizedReason:[@"Access the OctoPrint login for " stringByAppendingString:host]
                      reply:^(BOOL success, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{ ok = success; done = YES; });
    }];
    while (!done) {
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    }
    return ok;
}

static int account(NSString *operation, NSString *host) {
    BOOL show = [operation isEqual:@"show"];
    BOOL create = [operation isEqual:@"create"];
    const char *fdText = getenv("SPOOLUP_FD");
    int fd = fdText ? atoi(fdText) : -1;
    struct stat info;
    if (!show && (fd < 3 || fstat(fd, &info) || !S_ISFIFO(info.st_mode))) return 1;
    BOOL printer = [operation isEqual:@"printer"];
    if (!show && !create && !printer && ![operation isEqual:@"resume"]) return 1;
    if (!authenticate(host)) return 2;
    NSDictionary *item = @{(__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrService: [@"SpoolUp OctoPrint — " stringByAppendingString:host],
        (__bridge id)kSecAttrAccount: @"admin"};
    NSMutableDictionary *query = [item mutableCopy];
    query[(__bridge id)kSecReturnData] = @YES;
    CFTypeRef result = NULL;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &result);
    if (status != errSecSuccess && status != errSecItemNotFound) return 1;
    NSData *data = CFBridgingRelease(result);
    if (!create && !data) return 3;
    if (printer) {
        [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:NO] writeData:data];
        return 0;
    }
    if (show) {
        NSString *password = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
        NSAlert *alert = panel([@"OctoPrint — " stringByAppendingString:host],
            [@"Username   admin\nPassword   " stringByAppendingString:password]);
        [alert runModal];
        return 0;
    }
    NSString *action = !create ? @"Resume with the saved admin login." :
        (data ? @"Use the saved admin password for this new account." :
                @"Choose a password or leave both fields blank to generate one. Your login will be saved in Keychain.");
    NSAlert *alert = panel([@"Set up OctoPrint on " stringByAppendingString:host],
        [action stringByAppendingString:@"\n\nFor unanswered choices, enable internet checks and the plugin blocklist, and turn off usage tracking. Finish setup without restoring a backup. Leave updates, camera and printer setup for later.\n\nNever leave a print unattended. Never expose OctoPrint directly to the internet or forward ports to it. OctoPrint relies on community support (octoprint.org/support-octoprint)."]);
    NSStackView *stack = [NSStackView new];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    NSTextField *username = [NSTextField labelWithString:@"OctoPrint username    admin"];
    username.font = [NSFont boldSystemFontOfSize:14];
    [stack addArrangedSubview:username];
    NSSecureTextField *first = [NSSecureTextField new], *second = [NSSecureTextField new];
    if (!data) {
        first.placeholderString = @"Optional password (12+ characters)";
        second.placeholderString = @"Confirm password";
        for (NSSecureTextField *field in @[first, second]) {
            [field.widthAnchor constraintEqualToConstant:350].active = YES;
            [stack addArrangedSubview:field];
        }
    }
    NSButton *ack = [NSButton checkboxWithTitle:@"I understand the safety and support notices" target:nil action:nil];
    [stack addArrangedSubview:ack];
    stack.frame = NSMakeRect(0, 0, 360, stack.fittingSize.height);
    alert.accessoryView = stack;
    [alert addButtonWithTitle:@"Cancel"];
    [alert addButtonWithTitle:@"Finish Setup"];
    while ([alert runModal] == NSAlertSecondButtonReturn) {
        NSString *password = first.stringValue;
        if (ack.state != NSControlStateValueOn || ![password isEqual:second.stringValue] ||
            (password.length && (password.length < 12 || password.length > 128))) {
            [panel(@"Check your choices", @"Acknowledge the notices and enter matching passwords of 12 to 128 characters, or leave both password fields blank.") runModal];
            continue;
        }
        if (!data) {
            if (!password.length) {
                unsigned char buffer[24];
                if (SecRandomCopyBytes(kSecRandomDefault, sizeof(buffer), buffer)) return 1;
                password = [[NSData dataWithBytes:buffer length:sizeof(buffer)] base64EncodedStringWithOptions:0];
            }
            data = [password dataUsingEncoding:NSUTF8StringEncoding];
            NSMutableDictionary *entry = [item mutableCopy];
            entry[(__bridge id)kSecValueData] = data;
            entry[(__bridge id)kSecAttrAccessible] = (__bridge id)kSecAttrAccessibleWhenUnlockedThisDeviceOnly;
            if (SecItemAdd((__bridge CFDictionaryRef)entry, NULL) != errSecSuccess) return 1;
        }
        // A private inherited pipe, never terminal output.
        [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:NO] writeData:data];
        return 0;
    }
    return 2;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        if (argc == 2) {
            NSString *prompt = @(argv[1]);
            if (![prompt containsString:@"Are you sure you want to continue connecting"] ||
                ![prompt containsString:@"SHA256:"]) return 1;
            NSAlert *alert = panel(@"Verify your Raspberry Pi",
                [@"Compare this fingerprint with one obtained directly from your Pi. Cancel if you cannot verify it.\n\n" stringByAppendingString:prompt]);
            [alert addButtonWithTitle:@"Cancel"];
            [alert addButtonWithTitle:@"Fingerprints Match"];
            if ([alert runModal] != NSAlertSecondButtonReturn) return 1;
            puts("yes");
            return 0;
        }
        if (argc != 3) return 1;
        return account(@(argv[1]), @(argv[2]));
    }
}
