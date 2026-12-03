package com.example.bikes.manager

import com.example.bikes.model.Booking
import com.example.bikes.repository.BookingRepository
import java.time.OffsetDateTime
import java.util.UUID

interface ReturnManager {
  fun returnBike(bookingId: UUID): Booking

  fun closeOverdue(now: OffsetDateTime): Int
}

class DefaultReturnManager(
  private val bookingRepository: BookingRepository,
  private val invoiceManager: InvoiceManager
) : ReturnManager {
  override fun returnBike(bookingId: UUID): Booking {
    val now = OffsetDateTime.now()
    val booking = bookingRepository.byId(bookingId) ?: throw NoSuchElementException("Booking $bookingId not found")
    invoiceManager.chargeLateFee(booking, now)
    return bookingRepository.markReturned(bookingId, now)
  }

  override fun closeOverdue(now: OffsetDateTime): Int {
    val overdue = bookingRepository.overdue(now)
    overdue.forEach { invoiceManager.chargeLateFee(it, now) }
    return overdue.size
  }
}
