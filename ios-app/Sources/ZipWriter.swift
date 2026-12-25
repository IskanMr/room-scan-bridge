import Foundation

enum ZipWriterError: Error, LocalizedError {
    case invalidEntryName(String)
    case entryTooLarge(String)

    var errorDescription: String? {
        switch self {
        case .invalidEntryName(let name):
            return "Invalid ZIP entry name: \(name)"
        case .entryTooLarge(let name):
            return "ZIP entry exceeds 4 GB limit: \(name)"
        }
    }
}

/// Pure-Swift STORE-mode PKZIP writer with IEEE 802.3 CRC-32 (zero third-party or C-module deps).
enum ZipWriter {
    struct Entry {
        let name: String
        let data: Data
    }

    static func createStoreZip(entries: [Entry]) throws -> Data {
        var output = Data()
        var centralDirectory = Data()

        for entry in entries {
            try validate(entryName: entry.name)
            guard entry.data.count <= Int(UInt32.max) else {
                throw ZipWriterError.entryTooLarge(entry.name)
            }
            guard output.count <= Int(UInt32.max) else {
                throw ZipWriterError.entryTooLarge(entry.name)
            }

            let nameData = Data(entry.name.utf8)
            let crc = computeCRC32(entry.data)
            let size = UInt32(entry.data.count)
            let localOffset = UInt32(output.count)
            let flags: UInt16 = 0x0800 // UTF-8 filename flag
            let method: UInt16 = 0     // STORE (uncompressed; .usdz and .jpg are already compressed)
            let versionNeeded: UInt16 = 20

            // Local file header
            output.appendLE(UInt32(0x04034b50))
            output.appendLE(versionNeeded)
            output.appendLE(flags)
            output.appendLE(method)
            output.appendLE(UInt16(0)) // mod time
            output.appendLE(UInt16(0)) // mod date
            output.appendLE(crc)
            output.appendLE(size)      // compressed size
            output.appendLE(size)      // uncompressed size
            output.appendLE(UInt16(nameData.count))
            output.appendLE(UInt16(0)) // extra length
            output.append(nameData)
            output.append(entry.data)

            // Central directory file header
            centralDirectory.appendLE(UInt32(0x02014b50))
            centralDirectory.appendLE(versionNeeded) // version made by
            centralDirectory.appendLE(versionNeeded) // version needed
            centralDirectory.appendLE(flags)
            centralDirectory.appendLE(method)
            centralDirectory.appendLE(UInt16(0)) // mod time
            centralDirectory.appendLE(UInt16(0)) // mod date
            centralDirectory.appendLE(crc)
            centralDirectory.appendLE(size)      // compressed size
            centralDirectory.appendLE(size)      // uncompressed size
            centralDirectory.appendLE(UInt16(nameData.count))
            centralDirectory.appendLE(UInt16(0)) // extra length
            centralDirectory.appendLE(UInt16(0)) // comment length
            centralDirectory.appendLE(UInt16(0)) // disk number start
            centralDirectory.appendLE(UInt16(0)) // internal attrs
            centralDirectory.appendLE(UInt32(0)) // external attrs
            centralDirectory.appendLE(localOffset)
            centralDirectory.append(nameData)
        }

        let cdOffset = UInt32(output.count)
        let cdSize = UInt32(centralDirectory.count)
        let entryCount = UInt16(entries.count)
        output.append(centralDirectory)

        // End of central directory record
        output.appendLE(UInt32(0x06054b50))
        output.appendLE(UInt16(0)) // disk number
        output.appendLE(UInt16(0)) // cd start disk
        output.appendLE(entryCount)
        output.appendLE(entryCount)
        output.appendLE(cdSize)
        output.appendLE(cdOffset)
        output.appendLE(UInt16(0)) // comment length

        return output
    }

    private static func validate(entryName: String) throws {
        if entryName.isEmpty ||
            entryName.hasPrefix("/") ||
            entryName.hasPrefix("\\") ||
            entryName.contains("\\") ||
            entryName.contains(":") ||
            entryName.split(separator: "/").contains("..") {
            throw ZipWriterError.invalidEntryName(entryName)
        }
    }

    private static let crc32Table: [UInt32] = (0..<256).map { i -> UInt32 in
        var c = UInt32(i)
        for _ in 0..<8 {
            c = (c & 1) != 0 ? (0xEDB88320 ^ (c >> 1)) : (c >> 1)
        }
        return c
    }

    private static func computeCRC32(_ data: Data) -> UInt32 {
        var crc: UInt32 = 0xFFFFFFFF
        for byte in data {
            let idx = Int((crc ^ UInt32(byte)) & 0xFF)
            crc = crc32Table[idx] ^ (crc >> 8)
        }
        return crc ^ 0xFFFFFFFF
    }
}

private extension Data {
    mutating func appendLE(_ value: UInt16) {
        var le = value.littleEndian
        Swift.withUnsafeBytes(of: &le) { append(contentsOf: $0) }
    }

    mutating func appendLE(_ value: UInt32) {
        var le = value.littleEndian
        Swift.withUnsafeBytes(of: &le) { append(contentsOf: $0) }
    }
}
