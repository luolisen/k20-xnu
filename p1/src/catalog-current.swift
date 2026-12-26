// Only public StoreKit availability and value shape. Never serialize an
// account, an identifier, a locale or a country code.
import StoreKit

@_cdecl("p1_current_storefront")
public func currentStorefront(_ report: @escaping @convention(c) (Int32, Int32, Int32) -> Void) {
    Task {
        guard let value = await Storefront.current else {
            report(0, 0, 0)
            return
        }
        report(1, value.countryCode.utf8.count == 3 ? 1 : 0, value.id.isEmpty ? 0 : 1)
    }
}
