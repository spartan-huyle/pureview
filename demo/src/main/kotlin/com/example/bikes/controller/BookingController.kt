package com.example.bikes.controller

import com.example.bikes.manager.BookingManager
import com.example.bikes.manager.ReturnManager
import com.example.bikes.model.Booking
import com.example.bikes.model.CreateBookingRequest
import io.micronaut.http.annotation.Body
import io.micronaut.http.annotation.Controller
import io.micronaut.http.annotation.Get
import io.micronaut.http.annotation.PathVariable
import io.micronaut.http.annotation.Post
import java.util.UUID

@Controller("/api/bookings")
class BookingController(
  private val bookingManager: BookingManager,
  private val returnManager: ReturnManager
) {
  @Get("/{id}")
  fun detail(@PathVariable id: UUID): Booking = bookingManager.detail(id)

  @Post
  fun create(@Body request: CreateBookingRequest): Booking = bookingManager.create(request)

  @Post("/{id}/return")
  fun returnBike(@PathVariable id: UUID): Booking = returnManager.returnBike(id)
}
