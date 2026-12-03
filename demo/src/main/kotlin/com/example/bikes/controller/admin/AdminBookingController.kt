package com.example.bikes.controller.admin

import com.example.bikes.manager.ReturnManager
import com.example.bikes.model.Booking
import io.micronaut.http.annotation.Controller
import io.micronaut.http.annotation.PathVariable
import io.micronaut.http.annotation.Post
import java.util.UUID

@Controller("/api/admin/bookings")
class AdminBookingController(
  private val returnManager: ReturnManager
) {
  @Post("/{id}/force-return")
  fun forceReturn(@PathVariable id: UUID): Booking = returnManager.returnBike(id)
}
