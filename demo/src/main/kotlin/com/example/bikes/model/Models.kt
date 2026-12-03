package com.example.bikes.model

import java.time.OffsetDateTime
import java.util.UUID

enum class BookingState { ACTIVE, RETURNED, OVERDUE, CANCELLED }

data class Booking(
  val id: UUID,
  val userId: UUID,
  val bikeId: UUID,
  val state: BookingState,
  val startedAt: OffsetDateTime,
  val dueAt: OffsetDateTime,
  val returnedAt: OffsetDateTime? = null
)

data class Invoice(val id: UUID, val bookingId: UUID, val amountCents: Long, val reason: String)

data class CreateBookingRequest(val userId: UUID, val bikeId: UUID, val hours: Long)
