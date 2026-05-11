"""Orchestrator package — управление роем ботов.

Модули:
  settings — единый слой runtime-настроек (toggles + параметры политики)
  coverage — планер покрытия групп crawler-ботами с целевой загрузкой
  failover — state machine: бан/flood → grace → reassign → journal
  scheduler — paced discovery sessions + join_session_worker (human-rate)
  fleet    — аудит резервов, авто-promote после warmup, общая сводка
"""
