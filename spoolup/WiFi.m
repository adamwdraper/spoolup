// Single-use macOS permission broker. No password leaves this process.
#import <AppKit/AppKit.h>
#import <CoreLocation/CoreLocation.h>
#import <CoreWLAN/CoreWLAN.h>
#import <CommonCrypto/CommonKeyDerivation.h>
#import <sys/stat.h>
#import <unistd.h>

static void finish(NSString *ssid, NSString *psk) __attribute__((noreturn));
static void finish(NSString *ssid, NSString *psk) {
    NSDictionary *reply = @{@"ssid":ssid ?: @"", @"psk":psk ?: @""};
    NSData *json = [NSJSONSerialization dataWithJSONObject:reply options:0 error:nil];
    [[NSFileHandle fileHandleWithStandardOutput] writeData:json];
    exit(0);
}

@interface WiFiBroker : NSObject <NSApplicationDelegate, CLLocationManagerDelegate>
@property(nonatomic,strong) CLLocationManager *manager;
@property(nonatomic) BOOL requested;
@property(nonatomic) BOOL handled;
@end

@implementation WiFiBroker
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [NSApp activateIgnoringOtherApps:YES];
    self.manager = [CLLocationManager new];
    self.manager.delegate = self;
    [self locationManagerDidChangeAuthorization:self.manager];
}
- (void)locationManagerDidChangeAuthorization:(CLLocationManager *)manager {
    if (self.handled) return;
    switch (manager.authorizationStatus) {
        case kCLAuthorizationStatusNotDetermined:
            if (!self.requested) {
                self.requested = YES;
                [manager requestWhenInUseAuthorization];
            }
            return;
        case kCLAuthorizationStatusAuthorizedAlways:
            break;
        default: finish(nil,nil);
    }
    self.handled = YES;
    CWInterface *iface = [[CWWiFiClient sharedWiFiClient] interface];
    NSData *raw = iface.ssidData;
    NSString *name = raw ? [[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding] : nil;
    if (!name.length || raw.length > 32 || [name isEqualToString:@"<redacted>"] ||
        [name rangeOfCharacterFromSet:[NSCharacterSet controlCharacterSet]].location != NSNotFound)
        finish(nil,nil);
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"Use this Mac’s Wi-Fi for OctoPi?";
    alert.informativeText = [NSString stringWithFormat:
        @"Network: %@\n\nAllow SpoolUp to use the saved Wi-Fi password for this network only? A network key will be stored on the SD card if you install.", name];
    [alert addButtonWithTitle:@"Use Saved Wi-Fi"];
    [alert addButtonWithTitle:@"Enter Manually"];
    [alert.buttons[1] setKeyEquivalent:@"\e"];
    if ([alert runModal] != NSAlertFirstButtonReturn) finish(name,nil);
    if (![iface.ssidData isEqual:raw]) finish(nil,nil);
    NSString *password = nil;
    OSStatus result = CWKeychainFindWiFiPassword(kCWKeychainDomainSystem,raw,&password);
    if (result == errSecItemNotFound)
        result = CWKeychainFindWiFiPassword(kCWKeychainDomainUser,raw,&password);
    if (![iface.ssidData isEqual:raw]) finish(nil,nil);
    if (result != errSecSuccess || !password.length) finish(name,nil);
    NSData *phrase = [password dataUsingEncoding:NSASCIIStringEncoding];
    if (phrase.length < 8 || phrase.length > 63) finish(name,nil);
    unsigned char key[32];
    if (CCKeyDerivationPBKDF(kCCPBKDF2,phrase.bytes,phrase.length,raw.bytes,raw.length,
                              kCCPRFHmacAlgSHA1,4096,key,sizeof key) != 0) finish(name,nil);
    NSMutableString *hex = [NSMutableString string];
    for (unsigned i=0; i<sizeof key; ++i) [hex appendFormat:@"%02x",key[i]];
    finish(name,hex);
}
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        struct stat info;
        if (fstat(STDOUT_FILENO,&info) || !S_ISFIFO(info.st_mode)) return 2;
        if (argc == 2 && !strcmp(argv[1],"--test-transport")) finish(@"Test network",nil);
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        WiFiBroker *broker = [WiFiBroker new];
        [NSApp setDelegate:broker];
        [NSApp run];
    }
    return 0;
}
