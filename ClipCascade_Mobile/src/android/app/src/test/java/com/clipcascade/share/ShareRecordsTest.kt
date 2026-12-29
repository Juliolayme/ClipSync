package com.clipcascade.share

import java.io.IOException
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareRecordsTest {
    @Test fun aRecordWithDataIsMadeAndRead() {
        val piece = ByteArray(100) { it.toByte() }
        val record = ShareRecord.data(0x81020304L, piece, 10, 3)
        assertArrayEquals(byteArrayOf(2, 0x81.toByte(), 2, 3, 4, 10, 11, 12), record)
        assertTrue(ShareRecord.isData(record))
        assertEquals(0x81020304L, ShareRecord.transfer(record))
        // Without data it is none, and neither is JSON.
        for (other in listOf(ByteArray(0), byteArrayOf(2), record.copyOf(5), "\u0001{}abcdef".toByteArray())) {
            assertFalse(ShareRecord.isData(other))
        }
        assertThrows(IndexOutOfBoundsException::class.java) { ShareRecord.data(1, piece, 98, 3) }
    }

    @Test fun recordsWaitUnderTheirNumberAndAreTakenOnce() {
        val records = ShareRecords(limit = 10)
        val first = records.hold(ByteArray(4))
        val second = records.hold(ByteArray(6) { 1 })
        assertTrue(second > first)
        assertEquals(2, records.count)
        assertThrows(IOException::class.java) { records.hold(ByteArray(1)) }
        assertEquals(4, records.take(first).size)
        assertThrows(IOException::class.java) { records.take(first) }
        assertEquals(6, records.look(second).size)
        records.replace(second, ByteArray(2))
        assertEquals(2, records.look(second).size)
        // What is gone makes room again, also when it became smaller.
        val third = records.hold(ByteArray(8))
        records.drop(second)
        records.drop(second)
        records.drop(third)
        assertEquals(0, records.count)
        assertThrows(IOException::class.java) { records.replace(third, ByteArray(1)) }
        records.hold(ByteArray(10))
    }
}
