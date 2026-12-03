package com.example.bikes.manager

import com.example.bikes.model.Booking
import com.example.bikes.model.BookingState
import com.example.bikes.model.CreateBookingRequest
import com.example.bikes.repository.BookingRepository
import java.time.OffsetDateTime
import java.util.UUID

interface BookingManager {
  fun detail(id: UUID): Booking

  fun create(request: CreateBookingRequest): Booking
}

class DefaultBookingManager(
  private val bookingRepository: BookingRepository
) : BookingManager {
  override fun detail(id: UUID): Booking =
    bookingRepository.byId(id) ?: throw NoSuchElementException("Booking $id not found")

  override fun create(request: CreateBookingRequest): Booking {
    require(!bookingRepository.isUserRiding(request.userId)) { "User already has an active booking" }
    val now = OffsetDateTime.now()
    return bookingRepository.insert(
      Booking(
        id = UUID.randomUUID(),
        userId = request.userId,
        bikeId = request.bikeId,
        state = BookingState.ACTIVE,
        startedAt = now,
        dueAt = now.plusHours(request.hours)
      )
    )
  }
}
