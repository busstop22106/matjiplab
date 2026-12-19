// Vercel Serverless Function: 일 / 월 / 누적 방문자 수 카운터 (Supabase RPC)

const DEFAULT_SUPABASE_URL = 'https://kdfmwelktntsxvfmricu.supabase.co';
const DEFAULT_SUPABASE_KEY = 'sb_publishable_c7VsOGgl_suB0VF9lswSZg_ABXharZk';

function getKstParts() {
  const kst = new Date(Date.now() + 9 * 60 * 60 * 1000);
  const yyyy = kst.getUTCFullYear();
  const mm = String(kst.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(kst.getUTCDate()).padStart(2, '0');
  return { day: `${yyyy}-${mm}-${dd}`, month: `${yyyy}-${mm}` };
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store, max-age=0');

  const supabaseUrl = (process.env.SUPABASE_URL || DEFAULT_SUPABASE_URL).replace(/\/$/, '');
  const supabaseKey = process.env.SUPABASE_ANON_KEY || DEFAULT_SUPABASE_KEY;
  if (!supabaseUrl || !supabaseKey) {
    return res.status(200).json({ configured: false, day: null, month: null, total: null });
  }

  const { day: kstDay, month: kstMonth } = getKstParts();
  let incDay = false;
  let incMonth = false;
  let incTotal = false;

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
    incDay = body.day !== false;
    incMonth = body.month !== false;
    incTotal = body.total !== false;
  }

  try {
    const rpcRes = await fetch(`${supabaseUrl}/rest/v1/rpc/handle_visit`, {
      method: 'POST',
      headers: {
        apikey: supabaseKey,
        Authorization: `Bearer ${supabaseKey}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        p_day: kstDay,
        p_month: kstMonth,
        p_inc_day: incDay,
        p_inc_month: incMonth,
        p_inc_total: incTotal,
      }),
    });
    if (!rpcRes.ok) {
      return res.status(200).json({ configured: false, day: null, month: null, total: null });
    }
    const data = await rpcRes.json();
    return res.status(200).json({
      configured: true,
      kstDay,
      kstMonth,
      day: Number(data?.day) || 0,
      month: Number(data?.month) || 0,
      total: Number(data?.total) || 0,
    });
  } catch (err) {
    return res.status(200).json({ configured: false, day: null, month: null, total: null });
  }
}
