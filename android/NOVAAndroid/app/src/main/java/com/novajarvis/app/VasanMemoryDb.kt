package com.novajarvis.app

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.time.Instant

data class HistoryItem(
    val role: String,
    val content: String,
    val language: String,
    val createdAt: String,
)

data class VasanTask(
    val id: Long,
    val title: String,
    val status: String,
    val createdAt: String,
)

class VasanMemoryDb(context: Context) :
    SQLiteOpenHelper(context, "vasan_mobile_memory.db", null, 1) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'en',
                created_at TEXT NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS facts (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS action_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    private fun nowIso(): String = Instant.now().toString()

    fun addMessage(role: String, content: String, language: String = "en") {
        writableDatabase.insert(
            "conversations",
            null,
            ContentValues().apply {
                put("role", role)
                put("content", content)
                put("language", language)
                put("created_at", nowIso())
            }
        )
    }

    fun getRecentMessages(limit: Int = 30): List<HistoryItem> {
        val list = mutableListOf<HistoryItem>()
        readableDatabase.rawQuery(
            "SELECT role, content, language, created_at FROM conversations ORDER BY id DESC LIMIT ?",
            arrayOf(limit.toString())
        ).use { cur ->
            while (cur.moveToNext()) {
                list.add(
                    HistoryItem(
                        role = cur.getString(0),
                        content = cur.getString(1),
                        language = cur.getString(2),
                        createdAt = cur.getString(3),
                    )
                )
            }
        }
        return list.reversed()
    }

    fun clearHistory() {
        writableDatabase.delete("conversations", null, null)
    }

    fun addTask(title: String): Long {
        return writableDatabase.insert(
            "tasks",
            null,
            ContentValues().apply {
                put("title", title.trim())
                put("status", "pending")
                put("created_at", nowIso())
            }
        )
    }

    fun listTasks(onlyPending: Boolean = false): List<VasanTask> {
        val sql = if (onlyPending) {
            "SELECT id, title, status, created_at FROM tasks WHERE status = 'pending' ORDER BY id DESC"
        } else {
            "SELECT id, title, status, created_at FROM tasks ORDER BY id DESC LIMIT 30"
        }
        val items = mutableListOf<VasanTask>()
        readableDatabase.rawQuery(sql, null).use { cur ->
            while (cur.moveToNext()) {
                items.add(
                    VasanTask(
                        id = cur.getLong(0),
                        title = cur.getString(1),
                        status = cur.getString(2),
                        createdAt = cur.getString(3),
                    )
                )
            }
        }
        return items
    }

    fun completeTask(taskId: Long): Boolean {
        val rows = writableDatabase.update(
            "tasks",
            ContentValues().apply { put("status", "completed") },
            "id = ?",
            arrayOf(taskId.toString())
        )
        return rows > 0
    }

    fun saveFact(key: String, value: String) {
        writableDatabase.insertWithOnConflict(
            "facts",
            null,
            ContentValues().apply {
                put("key", key.trim().lowercase())
                put("value", value.trim())
                put("updated_at", nowIso())
            },
            SQLiteDatabase.CONFLICT_REPLACE
        )
    }

    fun getFact(key: String): String? {
        readableDatabase.rawQuery(
            "SELECT value FROM facts WHERE key = ?",
            arrayOf(key.trim().lowercase())
        ).use { cur ->
            return if (cur.moveToFirst()) cur.getString(0) else null
        }
    }

    fun getAllFacts(): Map<String, String> {
        val map = linkedMapOf<String, String>()
        readableDatabase.rawQuery("SELECT key, value FROM facts ORDER BY key ASC", null).use { cur ->
            while (cur.moveToNext()) {
                map[cur.getString(0)] = cur.getString(1)
            }
        }
        return map
    }

    fun logAction(action: String, status: String, details: String) {
        writableDatabase.insert(
            "action_logs",
            null,
            ContentValues().apply {
                put("action", action)
                put("status", status)
                put("details", details)
                put("created_at", nowIso())
            }
        )
    }
}
