package com.example.bikes.repository

import com.example.bikes.model.Booking
import com.example.bikes.model.BookingState
import java.time.OffsetDateTime
import java.util.UUID

interface BookingRepository {
  fun byId(id: UUID): Booking?

  fun insert(booking: Booking): Booking

  fun markReturned(id: UUID, at: OffsetDateTime): Booking

  fun overdue(now: OffsetDateTime): List<Booking>

  fun isUserRiding(userId: UUID): Boolean
}

class DefaultBookingRepository : BookingRepository {
  private val rows = mutableMapOf<UUID, Booking>()

  override fun byId(id: UUID): Booking? = rows[id]?.takeIf { it.state != BookingState.CANCELLED }

  override fun insert(booking: Booking): Booking {
    rows[booking.id] = booking
    return booking
  }

  override fun markReturned(id: UUID, at: OffsetDateTime): Booking {
    val booking = rows.getValue(id).copy(state = BookingState.RETURNED, returnedAt = at)
    rows[id] = booking
    return booking
  }

  override fun overdue(now: OffsetDateTime): List<Booking> =
    rows.values.filter { it.state == BookingState.ACTIVE && it.dueAt.isBefore(now) }

  override fun isUserRiding(userId: UUID): Boolean =
    rows.values.any { it.userId == userId && it.state == BookingState.ACTIVE }
}
