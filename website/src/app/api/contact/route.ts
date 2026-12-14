import { NextResponse } from "next/server";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const name = String(body?.name || "").trim();
    const email = String(body?.email || "").trim();
    const topic = String(body?.topic || "General").trim();
    const message = String(body?.message || "").trim();

    if (!name || !email || !email.includes("@") || message.length < 10) {
      return NextResponse.json(
        { ok: false, error: "Please provide a valid name, email address, and message (at least 10 characters)." },
        { status: 400 }
      );
    }

    return NextResponse.json({
      ok: true,
      ticketId: `APX-${Date.now().toString(36).toUpperCase()}`,
      received: { name, topic },
      note: "Inquiry validated cleanly. Thank you for reaching out to LinuxSujith / APEX.",
    });
  } catch {
    return NextResponse.json({ ok: false, error: "Invalid request payload." }, { status: 400 });
  }
}
