// Vercel Serverless Function: 일 / 월 / 누적 방문자 수 카운터
// Upstash Redis (Vercel Marketplace) 또는 Vercel KV REST API 사용 (추가 npm 의존성 없음)

function getKstParts() {
  const kst = new Date(Date.now() + 9 * 60 * 60 * 1000);
  const yyyy = kst.getUTCFullYear();
  const mm = String(kst.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(kst.getUTCDate()).padStart(2, '0');
  return { day: `${yyyy}-${mm}-${dd}`, month: `${yyyy}-${mm}` };
}

function getRedisConfig() {
  const url = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL;
  const token = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN;
  if (!url || !token) return null;
  return { url: url.replace(/\/$/, ''), token };
}

async function redisPipeline(cfg, commands) {
  const res = await fetch(`${cfg.url}/pipeline`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${cfg.token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(commands),
  });
  if (!res.ok) {
    throw new Error(`Redis pipeline failed: ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data) ? data.map((item) => item?.result ?? 0) : [];
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store, max-age=0');

  const cfg = getRedisConfig();
  if (!cfg) {
    return res.status(200).json({ configured: false, day: null, month: null, total: null });
  }

  const { day: kstDay, month: kstMonth } = getKstParts();
  const dayKey = `matjiplab:visits:day:${kstDay}`;
  const monthKey = `matjiplab:visits:month:${kstMonth}`;
  const totalKey = 'matjiplab:visits:total';

  try {
    if (req.method === 'POST') {
      let body = req.body;
      if (typeof body === 'string') {
        try {
          body = JSON.parse(body);
        } catch {
          body = {};
        }
      }
      body = body && typeof body === 'object' ? body : {};

      const incDay = body.day !== false;
      const incMonth = body.month !== false;
      const incTotal = body.total !== false;

      const cmds = [
        [incDay ? 'INCR' : 'GET', dayKey],
        [incMonth ? 'INCR' : 'GET', monthKey],
        [incTotal ? 'INCR' : 'GET', totalKey],
      ];
      if (incDay) cmds.push(['EXPIRE', dayKey, 60 * 60 * 24 * 45]);
      if (incMonth) cmds.push(['EXPIRE', monthKey, 60 * 60 * 24 * 400]);

      const [d, m, t] = await redisPipeline(cfg, cmds);
      return res.status(200).json({
        configured: true,
        kstDay,
        kstMonth,
        day: Number(d) || 0,
        month: Number(m) || 0,
        total: Number(t) || 0,
      });
    }

    const [d, m, t] = await redisPipeline(cfg, [
      ['GET', dayKey],
      ['GET', monthKey],
      ['GET', totalKey],
    ]);
    return res.status(200).json({
      configured: true,
      kstDay,
      kstMonth,
      day: Number(d) || 0,
      month: Number(m) || 0,
      total: Number(t) || 0,
    });
  } catch (err) {
    return res.status(200).json({ configured: false, day: null, month: null, total: null });
  }
}
