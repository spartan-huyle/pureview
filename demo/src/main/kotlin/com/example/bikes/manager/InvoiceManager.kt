package com.example.bikes.manager

import com.example.bikes.model.Booking
import com.example.bikes.model.BookingState
import com.example.bikes.model.Invoice
import com.example.bikes.repository.InvoiceRepository
import java.time.Duration
import java.time.OffsetDateTime
import java.util.UUID

interface InvoiceManager {
  fun chargeLateFee(booking: Booking, at: OffsetDateTime): Invoice?
}

class DefaultInvoiceManager(
  private val invoiceRepository: InvoiceRepository
) : InvoiceManager {
  override fun chargeLateFee(booking: Booking, at: OffsetDateTime): Invoice? {
    if (booking.state == BookingState.CANCELLED) return null
    val lateMinutes = Duration.between(booking.dueAt, at).toMinutes()
    if (lateMinutes <= 0) return null
    return invoiceRepository.insert(
      Invoice(UUID.randomUUID(), booking.id, lateFeeCents(lateMinutes), "late return")
    )
  }

  private fun lateFeeCents(lateMinutes: Long): Long = lateMinutes * LATE_FEE_CENTS_PER_MINUTE

  companion object {
    const val LATE_FEE_CENTS_PER_MINUTE = 5L
  }
}
