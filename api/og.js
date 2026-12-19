import { ImageResponse } from '@vercel/og';

// Node.js 런타임(기본값)으로 실행한다.
// Edge Function은 Hobby 한도 1MB를 @vercel/og 번들(1.23MB)이 초과해 배포 실패.
// Node 함수는 한도가 훨씬 커서 문제없고, @vercel/og 1.2.0은 Node 빌드를 제공한다.

// 한글 폰트: ImageResponse 기본 폰트는 한글을 지원하지 않아
// Pretendard 정적 woff를 CDN에서 가져와 fonts 옵션에 넣는다.
const FONT_BASE =
  'https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/packages/pretendard/dist/web/static/woff';

let fontsPromise = null;

function loadFonts() {
  if (!fontsPromise) {
    fontsPromise = (async () => {
      try {
        const specs = [
          ['Pretendard-Black.woff', 900],
          ['Pretendard-ExtraBold.woff', 800],
          ['Pretendard-Regular.woff', 400],
        ];
        const fonts = await Promise.all(
          specs.map(async ([file, weight]) => {
            const res = await fetch(`${FONT_BASE}/${file}`);
            if (!res.ok) throw new Error(`font fetch failed: ${file} ${res.status}`);
            return {
              name: 'Pretendard',
              data: await res.arrayBuffer(),
              weight,
              style: 'normal',
            };
          }),
        );
        return fonts;
      } catch (err) {
        // 폰트를 못 가져오면 기본 폰트로 폴백 (이미지 자체는 생성)
        fontsPromise = null;
        return undefined;
      }
    })();
  }
  return fontsPromise;
}

// JSX 없이 satori 요소 객체로 구성
function el(type, style, children) {
  return { type, props: { style, children } };
}

function logoCell(char) {
  return el(
    'div',
    {
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      width: 214,
      height: 228,
      backgroundColor: '#f7f5ee',
      color: '#c62f1d',
      fontSize: 168,
      fontWeight: 900,
      lineHeight: 1,
    },
    char,
  );
}

export default async function handler(req, res) {
  const fonts = await loadFonts();

  const image = el(
    'div',
    {
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      justifyContent: 'center',
      width: '100%',
      height: '100%',
      backgroundColor: '#14594a',
      fontFamily: 'Pretendard, sans-serif',
    },
    [
      // 로고: 초록 테두리 박스 3개 + 빨간 글자
      el(
        'div',
        {
          display: 'flex',
          gap: 12,
          padding: 12,
          backgroundColor: '#0e4a3d',
        },
        [logoCell('또'), logoCell('간'), logoCell('집')],
      ),
      // 부제
      el(
        'div',
        {
          display: 'flex',
          marginTop: 44,
          color: '#ffffff',
          fontSize: 64,
          fontWeight: 800,
          letterSpacing: -1,
          lineHeight: 1.2,
        },
        '또간집 본편·댓글 맛집 지도',
      ),
      el(
        'div',
        {
          display: 'flex',
          marginTop: 18,
          color: '#d8e8e1',
          fontSize: 36,
          fontWeight: 400,
          lineHeight: 1.2,
        },
        '댓글 40,522개 분석 · 맛집 2,095곳',
      ),
      // 빨간 포인트 바
      el('div', {
        display: 'flex',
        marginTop: 28,
        width: 68,
        height: 9,
        borderRadius: 5,
        backgroundColor: '#c62f1d',
      }),
    ],
  );

  const response = new ImageResponse(image, {
    width: 1200,
    height: 630,
    ...(fonts ? { fonts } : {}),
  });

  // Node 핸들러(req/res)라 Response를 버퍼로 변환해 보낸다.
  const buffer = Buffer.from(await response.arrayBuffer());
  res.setHeader('Content-Type', 'image/png');
  res.setHeader(
    'Cache-Control',
    'public, max-age=86400, s-maxage=604800, immutable',
  );
  res.status(200).send(buffer);
}
