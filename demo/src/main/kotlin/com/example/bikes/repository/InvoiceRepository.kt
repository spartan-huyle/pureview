package com.example.bikes.repository

import com.example.bikes.model.Invoice
import java.util.UUID

interface InvoiceRepository {
  fun insert(invoice: Invoice): Invoice

  fun byBookingId(bookingId: UUID): List<Invoice>
}

class DefaultInvoiceRepository : InvoiceRepository {
  private val rows = mutableListOf<Invoice>()

  override fun insert(invoice: Invoice): Invoice {
    rows += invoice
    return invoice
  }

  override fun byBookingId(bookingId: UUID): List<Invoice> = rows.filter { it.bookingId == bookingId }
}
