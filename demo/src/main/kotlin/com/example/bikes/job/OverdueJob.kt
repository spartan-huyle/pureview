package com.example.bikes.job

import com.example.bikes.manager.ReturnManager
import io.micronaut.scheduling.annotation.Scheduled
import java.time.OffsetDateTime

class OverdueJob(
  private val returnManager: ReturnManager
) {
  @Scheduled(fixedDelay = "5m")
  fun run() {
    returnManager.closeOverdue(OffsetDateTime.now())
  }
}
