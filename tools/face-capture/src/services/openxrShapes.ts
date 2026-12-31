/**
 * Khronos OpenXR XR_ANDROID_face_tracking (68 Semantic Blendshapes)
 * Aligned with Google GNM v4 & GNM OpenXR Expression Mapper v4:
 *   - Indices 0..62  : 63 Facial FACS blendshapes
 *   - Indices 63..67 : 5 Tongue articulation blendshapes
 *
 * Also provides calibrated bidirectional conversion between 52 ARKit (Face Cap)
 * and 68 OpenXR blendshapes.
 */

export type OpenXrCategory = 'brows' | 'eyes' | 'cheeks' | 'jaw' | 'mouth' | 'tongue';

export interface OpenXrShapeDef {
  index: number;
  name: string;
  enumName: string;
  labelRu: string;
  category: OpenXrCategory;
  description: string;
}

export interface Tongue5DofMetrics {
  out: number;        // 0..1 protrusion
  left: number;       // 0..1 left lateral deflection
  right: number;      // 0..1 right lateral deflection
  up: number;         // 0..1 tip elevation
  down: number;       // 0..1 tip depression
  confidence: number; // 0..1 detection confidence
  source: 'glr-66' | 'optical-cv' | 'none';
}

export const OPENXR_SHAPES: OpenXrShapeDef[] = [
  // 0..1 Brows Lowerer
  { index: 0, name: 'browLowererL', enumName: 'BROW_LOWERER_L', labelRu: 'Опускание левой брови', category: 'brows', description: 'Lowering of the left eyebrow' },
  { index: 1, name: 'browLowererR', enumName: 'BROW_LOWERER_R', labelRu: 'Опускание правой брови', category: 'brows', description: 'Lowering of the right eyebrow' },
  // 2..7 Cheeks
  { index: 2, name: 'cheekPuffL', enumName: 'CHEEK_PUFF_L', labelRu: 'Надувание левой щеки', category: 'cheeks', description: 'Puffing outward of the left cheek' },
  { index: 3, name: 'cheekPuffR', enumName: 'CHEEK_PUFF_R', labelRu: 'Надувание правой щеки', category: 'cheeks', description: 'Puffing outward of the right cheek' },
  { index: 4, name: 'cheekRaiserL', enumName: 'CHEEK_RAISER_L', labelRu: 'Поднятие левой щеки', category: 'cheeks', description: 'Raising of the left cheek' },
  { index: 5, name: 'cheekRaiserR', enumName: 'CHEEK_RAISER_R', labelRu: 'Поднятие правой щеки', category: 'cheeks', description: 'Raising of the right cheek' },
  { index: 6, name: 'cheekSuckL', enumName: 'CHEEK_SUCK_L', labelRu: 'Втягивание левой щеки', category: 'cheeks', description: 'Inward suction of the left cheek' },
  { index: 7, name: 'cheekSuckR', enumName: 'CHEEK_SUCK_R', labelRu: 'Втягивание правой щеки', category: 'cheeks', description: 'Inward suction of the right cheek' },
  // 8..9 Chin
  { index: 8, name: 'chinRaiserB', enumName: 'CHIN_RAISER_B', labelRu: 'Поднятие подбородка (низ)', category: 'mouth', description: 'Upward push of the bottom chin/lower lip' },
  { index: 9, name: 'chinRaiserT', enumName: 'CHIN_RAISER_T', labelRu: 'Поднятие подбородка (верх)', category: 'mouth', description: 'Upward push of the upper lip center' },
  // 10..11 Dimpler
  { index: 10, name: 'dimplerL', enumName: 'DIMPLER_L', labelRu: 'Ямочка слева', category: 'mouth', description: 'Backward pull of the left mouth corner' },
  { index: 11, name: 'dimplerR', enumName: 'DIMPLER_R', labelRu: 'Ямочка справа', category: 'mouth', description: 'Backward pull of the right mouth corner' },
  // 12..21 Eyes Closed & Look
  { index: 12, name: 'eyesClosedL', enumName: 'EYES_CLOSED_L', labelRu: 'Закрытие левого глаза', category: 'eyes', description: 'Closure of the left eyelid' },
  { index: 13, name: 'eyesClosedR', enumName: 'EYES_CLOSED_R', labelRu: 'Закрытие правого глаза', category: 'eyes', description: 'Closure of the right eyelid' },
  { index: 14, name: 'eyesLookDownL', enumName: 'EYES_LOOK_DOWN_L', labelRu: 'Левый глаз вниз', category: 'eyes', description: 'Downward gaze of the left eye' },
  { index: 15, name: 'eyesLookDownR', enumName: 'EYES_LOOK_DOWN_R', labelRu: 'Правый глаз вниз', category: 'eyes', description: 'Downward gaze of the right eye' },
  { index: 16, name: 'eyesLookLeftL', enumName: 'EYES_LOOK_LEFT_L', labelRu: 'Левый глаз влево', category: 'eyes', description: 'Leftward gaze of the left eye' },
  { index: 17, name: 'eyesLookLeftR', enumName: 'EYES_LOOK_LEFT_R', labelRu: 'Правый глаз влево', category: 'eyes', description: 'Leftward gaze of the right eye' },
  { index: 18, name: 'eyesLookRightL', enumName: 'EYES_LOOK_RIGHT_L', labelRu: 'Левый глаз вправо', category: 'eyes', description: 'Rightward gaze of the left eye' },
  { index: 19, name: 'eyesLookRightR', enumName: 'EYES_LOOK_RIGHT_R', labelRu: 'Правый глаз вправо', category: 'eyes', description: 'Rightward gaze of the right eye' },
  { index: 20, name: 'eyesLookUpL', enumName: 'EYES_LOOK_UP_L', labelRu: 'Левый глаз вверх', category: 'eyes', description: 'Upward gaze of the left eye' },
  { index: 21, name: 'eyesLookUpR', enumName: 'EYES_LOOK_UP_R', labelRu: 'Правый глаз вверх', category: 'eyes', description: 'Upward gaze of the right eye' },
  // 22..23 Inner Brow Raiser
  { index: 22, name: 'innerBrowRaiserL', enumName: 'INNER_BROW_RAISER_L', labelRu: 'Внутр. левая бровь вверх', category: 'brows', description: 'Upward pull of the inner left eyebrow' },
  { index: 23, name: 'innerBrowRaiserR', enumName: 'INNER_BROW_RAISER_R', labelRu: 'Внутр. правая бровь вверх', category: 'brows', description: 'Upward pull of the inner right eyebrow' },
  // 24..27 Jaw
  { index: 24, name: 'jawDrop', enumName: 'JAW_DROP', labelRu: 'Открытие челюсти', category: 'jaw', description: 'Downward opening of the lower jaw' },
  { index: 25, name: 'jawSidewaysLeft', enumName: 'JAW_SIDEWAYS_LEFT', labelRu: 'Челюсть влево', category: 'jaw', description: 'Lateral shift of jaw to the left' },
  { index: 26, name: 'jawSidewaysRight', enumName: 'JAW_SIDEWAYS_RIGHT', labelRu: 'Челюсть вправо', category: 'jaw', description: 'Lateral shift of jaw to the right' },
  { index: 27, name: 'jawThrust', enumName: 'JAW_THRUST', labelRu: 'Выдвижение челюсти вперёд', category: 'jaw', description: 'Forward thrust of the lower jaw' },
  // 28..29 Lid Tightener
  { index: 28, name: 'lidTightenerL', enumName: 'LID_TIGHTENER_L', labelRu: 'Прищур левого века', category: 'eyes', description: 'Squinting / tightening of left eyelids' },
  { index: 29, name: 'lidTightenerR', enumName: 'LID_TIGHTENER_R', labelRu: 'Прищур правого века', category: 'eyes', description: 'Squinting / tightening of right eyelids' },
  // 30..54 Lips & Mouth
  { index: 30, name: 'lipCornerDepressorL', enumName: 'LIP_CORNER_DEPRESSOR_L', labelRu: 'Опускание левого уголка', category: 'mouth', description: 'Downward pull of left mouth corner' },
  { index: 31, name: 'lipCornerDepressorR', enumName: 'LIP_CORNER_DEPRESSOR_R', labelRu: 'Опускание правого уголка', category: 'mouth', description: 'Downward pull of right mouth corner' },
  { index: 32, name: 'lipCornerPullerL', enumName: 'LIP_CORNER_PULLER_L', labelRu: 'Улыбка левым уголком', category: 'mouth', description: 'Upward/outward smile pull of left corner' },
  { index: 33, name: 'lipCornerPullerR', enumName: 'LIP_CORNER_PULLER_R', labelRu: 'Улыбка правым уголком', category: 'mouth', description: 'Upward/outward smile pull of right corner' },
  { index: 34, name: 'lipFunnelerLB', enumName: 'LIP_FUNNELER_LB', labelRu: 'Воронка губ (лев. низ)', category: 'mouth', description: 'Funneling of lower-left lip' },
  { index: 35, name: 'lipFunnelerLT', enumName: 'LIP_FUNNELER_LT', labelRu: 'Воронка губ (лев. верх)', category: 'mouth', description: 'Funneling of upper-left lip' },
  { index: 36, name: 'lipFunnelerRB', enumName: 'LIP_FUNNELER_RB', labelRu: 'Воронка губ (прав. низ)', category: 'mouth', description: 'Funneling of lower-right lip' },
  { index: 37, name: 'lipFunnelerRT', enumName: 'LIP_FUNNELER_RT', labelRu: 'Воронка губ (прав. верх)', category: 'mouth', description: 'Funneling of upper-right lip' },
  { index: 38, name: 'lipPressorL', enumName: 'LIP_PRESSOR_L', labelRu: 'Сжатие губ слева', category: 'mouth', description: 'Vertical compression of left side lips' },
  { index: 39, name: 'lipPressorR', enumName: 'LIP_PRESSOR_R', labelRu: 'Сжатие губ справа', category: 'mouth', description: 'Vertical compression of right side lips' },
  { index: 40, name: 'lipPuckerL', enumName: 'LIP_PUCKER_L', labelRu: 'Губы трубочкой (слева)', category: 'mouth', description: 'Puckering of left side of lips' },
  { index: 41, name: 'lipPuckerR', enumName: 'LIP_PUCKER_R', labelRu: 'Губы трубочкой (справа)', category: 'mouth', description: 'Puckering of right side of lips' },
  { index: 42, name: 'lipStretcherL', enumName: 'LIP_STRETCHER_L', labelRu: 'Растяжение губ влево', category: 'mouth', description: 'Horizontal stretching of left mouth corner' },
  { index: 43, name: 'lipStretcherR', enumName: 'LIP_STRETCHER_R', labelRu: 'Растяжение губ вправо', category: 'mouth', description: 'Horizontal stretching of right mouth corner' },
  { index: 44, name: 'lipSuckLB', enumName: 'LIP_SUCK_LB', labelRu: 'Подворот нижней губы (Л)', category: 'mouth', description: 'Inward roll of lower-left lip' },
  { index: 45, name: 'lipSuckLT', enumName: 'LIP_SUCK_LT', labelRu: 'Подворот верхней губы (Л)', category: 'mouth', description: 'Inward roll of upper-left lip' },
  { index: 46, name: 'lipSuckRB', enumName: 'LIP_SUCK_RB', labelRu: 'Подворот нижней губы (П)', category: 'mouth', description: 'Inward roll of lower-right lip' },
  { index: 47, name: 'lipSuckRT', enumName: 'LIP_SUCK_RT', labelRu: 'Подворот верхней губы (П)', category: 'mouth', description: 'Inward roll of upper-right lip' },
  { index: 48, name: 'lipTightenerL', enumName: 'LIP_TIGHTENER_L', labelRu: 'Напряжение губ слева', category: 'mouth', description: 'Tightening of left side lip contour' },
  { index: 49, name: 'lipTightenerR', enumName: 'LIP_TIGHTENER_R', labelRu: 'Напряжение губ справа', category: 'mouth', description: 'Tightening of right side lip contour' },
  { index: 50, name: 'lipsToward', enumName: 'LIPS_TOWARD', labelRu: 'Смыкание губ при открытой челюсти', category: 'mouth', description: 'Closing lips together while jaw drops' },
  { index: 51, name: 'lowerLipDepressorL', enumName: 'LOWER_LIP_DEPRESSOR_L', labelRu: 'Нижняя губа вниз (Л)', category: 'mouth', description: 'Downward pull of left lower lip' },
  { index: 52, name: 'lowerLipDepressorR', enumName: 'LOWER_LIP_DEPRESSOR_R', labelRu: 'Нижняя губа вниз (П)', category: 'mouth', description: 'Downward pull of right lower lip' },
  { index: 53, name: 'mouthLeft', enumName: 'MOUTH_LEFT', labelRu: 'Сдвиг рта влево', category: 'mouth', description: 'Lateral translation of mouth to left' },
  { index: 54, name: 'mouthRight', enumName: 'MOUTH_RIGHT', labelRu: 'Сдвиг рта вправо', category: 'mouth', description: 'Lateral translation of mouth to right' },
  // 55..56 Nose
  { index: 55, name: 'noseWrinklerL', enumName: 'NOSE_WRINKLER_L', labelRu: 'Сморщивание носа (Л)', category: 'cheeks', description: 'Wrinkling / sneering of left nostril' },
  { index: 56, name: 'noseWrinklerR', enumName: 'NOSE_WRINKLER_R', labelRu: 'Сморщивание носа (П)', category: 'cheeks', description: 'Wrinkling / sneering of right nostril' },
  // 57..58 Outer Brow
  { index: 57, name: 'outerBrowRaiserL', enumName: 'OUTER_BROW_RAISER_L', labelRu: 'Внешняя левая бровь вверх', category: 'brows', description: 'Upward raise of outer left eyebrow' },
  { index: 58, name: 'outerBrowRaiserR', enumName: 'OUTER_BROW_RAISER_R', labelRu: 'Внешняя правая бровь вверх', category: 'brows', description: 'Upward raise of outer right eyebrow' },
  // 59..60 Upper Lid Raiser
  { index: 59, name: 'upperLidRaiserL', enumName: 'UPPER_LID_RAISER_L', labelRu: 'Левый глаз распахнут', category: 'eyes', description: 'Widening of upper left eyelid' },
  { index: 60, name: 'upperLidRaiserR', enumName: 'UPPER_LID_RAISER_R', labelRu: 'Правый глаз распахнут', category: 'eyes', description: 'Widening of upper right eyelid' },
  // 61..62 Upper Lip Raiser
  { index: 61, name: 'upperLipRaiserL', enumName: 'UPPER_LIP_RAISER_L', labelRu: 'Верхняя губа вверх (Л)', category: 'mouth', description: 'Upward pull of left upper lip' },
  { index: 62, name: 'upperLipRaiserR', enumName: 'UPPER_LIP_RAISER_R', labelRu: 'Верхняя губа вверх (П)', category: 'mouth', description: 'Upward pull of right upper lip' },
  // 63..67 Tongue (5 OpenXR Tongue Channels)
  { index: 63, name: 'tongueOut', enumName: 'TONGUE_OUT', labelRu: 'Язык наружу (вперёд)', category: 'tongue', description: 'Forward protrusion of the tongue' },
  { index: 64, name: 'tongueLeft', enumName: 'TONGUE_LEFT', labelRu: 'Язык влево', category: 'tongue', description: 'Lateral deflection of tongue toward left' },
  { index: 65, name: 'tongueRight', enumName: 'TONGUE_RIGHT', labelRu: 'Язык вправо', category: 'tongue', description: 'Lateral deflection of tongue toward right' },
  { index: 66, name: 'tongueUp', enumName: 'TONGUE_UP', labelRu: 'Кончик языка вверх', category: 'tongue', description: 'Upward elevation of tongue tip' },
  { index: 67, name: 'tongueDown', enumName: 'TONGUE_DOWN', labelRu: 'Кончик языка вниз', category: 'tongue', description: 'Downward depression of tongue tip' },
];

export const OPENXR_IDX = {
  BROW_LOWERER_L: 0,
  BROW_LOWERER_R: 1,
  CHEEK_PUFF_L: 2,
  CHEEK_PUFF_R: 3,
  CHEEK_RAISER_L: 4,
  CHEEK_RAISER_R: 5,
  CHEEK_SUCK_L: 6,
  CHEEK_SUCK_R: 7,
  CHIN_RAISER_B: 8,
  CHIN_RAISER_T: 9,
  DIMPLER_L: 10,
  DIMPLER_R: 11,
  EYES_CLOSED_L: 12,
  EYES_CLOSED_R: 13,
  EYES_LOOK_DOWN_L: 14,
  EYES_LOOK_DOWN_R: 15,
  EYES_LOOK_LEFT_L: 16,
  EYES_LOOK_LEFT_R: 17,
  EYES_LOOK_RIGHT_L: 18,
  EYES_LOOK_RIGHT_R: 19,
  EYES_LOOK_UP_L: 20,
  EYES_LOOK_UP_R: 21,
  INNER_BROW_RAISER_L: 22,
  INNER_BROW_RAISER_R: 23,
  JAW_DROP: 24,
  JAW_SIDEWAYS_LEFT: 25,
  JAW_SIDEWAYS_RIGHT: 26,
  JAW_THRUST: 27,
  LID_TIGHTENER_L: 28,
  LID_TIGHTENER_R: 29,
  LIP_CORNER_DEPRESSOR_L: 30,
  LIP_CORNER_DEPRESSOR_R: 31,
  LIP_CORNER_PULLER_L: 32,
  LIP_CORNER_PULLER_R: 33,
  LIP_FUNNELER_LB: 34,
  LIP_FUNNELER_LT: 35,
  LIP_FUNNELER_RB: 36,
  LIP_FUNNELER_RT: 37,
  LIP_PRESSOR_L: 38,
  LIP_PRESSOR_R: 39,
  LIP_PUCKER_L: 40,
  LIP_PUCKER_R: 41,
  LIP_STRETCHER_L: 42,
  LIP_STRETCHER_R: 43,
  LIP_SUCK_LB: 44,
  LIP_SUCK_LT: 45,
  LIP_SUCK_RB: 46,
  LIP_SUCK_RT: 47,
  LIP_TIGHTENER_L: 48,
  LIP_TIGHTENER_R: 49,
  LIPS_TOWARD: 50,
  LOWER_LIP_DEPRESSOR_L: 51,
  LOWER_LIP_DEPRESSOR_R: 52,
  MOUTH_LEFT: 53,
  MOUTH_RIGHT: 54,
  NOSE_WRINKLER_L: 55,
  NOSE_WRINKLER_R: 56,
  OUTER_BROW_RAISER_L: 57,
  OUTER_BROW_RAISER_R: 58,
  UPPER_LID_RAISER_L: 59,
  UPPER_LID_RAISER_R: 60,
  UPPER_LIP_RAISER_L: 61,
  UPPER_LIP_RAISER_R: 62,
  TONGUE_OUT: 63,
  TONGUE_LEFT: 64,
  TONGUE_RIGHT: 65,
  TONGUE_UP: 66,
  TONGUE_DOWN: 67,
} as const;

export const OPENXR_CATEGORY_LABELS: Record<OpenXrCategory, { en: string; ru: string }> = {
  brows: { en: 'Brows', ru: 'Брови' },
  eyes: { en: 'Eyes', ru: 'Глаза' },
  cheeks: { en: 'Cheeks & Nose', ru: 'Щёки и нос' },
  jaw: { en: 'Jaw', ru: 'Челюсть' },
  mouth: { en: 'Mouth & Lips', ru: 'Рот и губы' },
  tongue: { en: 'Tongue (5-DOF)', ru: 'Язык (5 осей)' },
};

const clamp01 = (v: number): number => {
  if (!Number.isFinite(v)) return 0;
  return v < 0 ? 0 : v > 1 ? 1 : v;
};

/**
 * Convert 52 ARKit (Face Cap order) + optional 5-DOF tongue vector -> 68 OpenXR blendshapes.
 * Works both with and without GLR v4 models.
 */
export function arkit52ToOpenXr68(
  arkit: readonly number[],
  tongue?: Partial<Tongue5DofMetrics>
): number[] {
  const a = (i: number) => clamp01(arkit[i] ?? 0);
  const xr = new Array<number>(68).fill(0);

  // Brows
  xr[0] = a(1);  // BROW_LOWERER_L <- browDown_L
  xr[1] = a(2);  // BROW_LOWERER_R <- browDown_R
  xr[22] = a(0); // INNER_BROW_RAISER_L <- browInnerUp
  xr[23] = a(0); // INNER_BROW_RAISER_R <- browInnerUp
  xr[57] = a(3); // OUTER_BROW_RAISER_L <- browOuterUp_L
  xr[58] = a(4); // OUTER_BROW_RAISER_R <- browOuterUp_R

  // Cheeks & Nose
  xr[2] = a(19); // CHEEK_PUFF_L <- cheekPuff
  xr[3] = a(19); // CHEEK_PUFF_R <- cheekPuff
  xr[4] = a(20); // CHEEK_RAISER_L <- cheekSquint_L
  xr[5] = a(21); // CHEEK_RAISER_R <- cheekSquint_R
  // Cheek suck approximates inward compression when pucker + lip roll active without puff
  const suckEst = clamp01((a(29) * 0.45 + (a(32) + a(33)) * 0.25) * (1 - a(19)));
  xr[6] = suckEst;
  xr[7] = suckEst;
  xr[55] = a(22); // NOSE_WRINKLER_L <- noseSneer_L
  xr[56] = a(23); // NOSE_WRINKLER_R <- noseSneer_R

  // Eyes (Note: ARKit eyeLookIn_L looks toward nose = RIGHT, eyeLookOut_L = LEFT)
  xr[12] = a(13); // EYES_CLOSED_L <- eyeBlink_L
  xr[13] = a(14); // EYES_CLOSED_R <- eyeBlink_R
  xr[14] = a(7);  // EYES_LOOK_DOWN_L <- eyeLookDown_L
  xr[15] = a(8);  // EYES_LOOK_DOWN_R <- eyeLookDown_R
  xr[16] = a(11); // EYES_LOOK_LEFT_L <- eyeLookOut_L
  xr[17] = a(10); // EYES_LOOK_LEFT_R <- eyeLookIn_R
  xr[18] = a(9);  // EYES_LOOK_RIGHT_L <- eyeLookIn_L
  xr[19] = a(12); // EYES_LOOK_RIGHT_R <- eyeLookOut_R
  xr[20] = a(5);  // EYES_LOOK_UP_L <- eyeLookUp_L
  xr[21] = a(6);  // EYES_LOOK_UP_R <- eyeLookUp_R
  xr[28] = a(15); // LID_TIGHTENER_L <- eyeSquint_L
  xr[29] = a(16); // LID_TIGHTENER_R <- eyeSquint_R
  xr[59] = a(17); // UPPER_LID_RAISER_L <- eyeWide_L
  xr[60] = a(18); // UPPER_LID_RAISER_R <- eyeWide_R

  // Jaw
  xr[24] = a(24); // JAW_DROP <- jawOpen
  xr[25] = a(26); // JAW_SIDEWAYS_LEFT <- jawLeft
  xr[26] = a(27); // JAW_SIDEWAYS_RIGHT <- jawRight
  xr[27] = a(25); // JAW_THRUST <- jawForward

  // Mouth & Lips
  xr[8] = a(35);  // CHIN_RAISER_B <- mouthShrugLower
  xr[9] = a(34);  // CHIN_RAISER_T <- mouthShrugUpper
  xr[10] = a(41); // DIMPLER_L <- mouthDimple_L
  xr[11] = a(42); // DIMPLER_R <- mouthDimple_R
  xr[30] = a(39); // LIP_CORNER_DEPRESSOR_L <- mouthFrown_L
  xr[31] = a(40); // LIP_CORNER_DEPRESSOR_R <- mouthFrown_R
  xr[32] = a(37); // LIP_CORNER_PULLER_L <- mouthSmile_L
  xr[33] = a(38); // LIP_CORNER_PULLER_R <- mouthSmile_R
  xr[34] = a(28); // LIP_FUNNELER_LB <- mouthFunnel
  xr[35] = a(28); // LIP_FUNNELER_LT <- mouthFunnel
  xr[36] = a(28); // LIP_FUNNELER_RB <- mouthFunnel
  xr[37] = a(28); // LIP_FUNNELER_RT <- mouthFunnel
  xr[38] = a(47); // LIP_PRESSOR_L <- mouthPress_L
  xr[39] = a(48); // LIP_PRESSOR_R <- mouthPress_R
  xr[40] = a(29); // LIP_PUCKER_L <- mouthPucker
  xr[41] = a(29); // LIP_PUCKER_R <- mouthPucker
  xr[42] = a(49); // LIP_STRETCHER_L <- mouthStretch_L
  xr[43] = a(50); // LIP_STRETCHER_R <- mouthStretch_R
  xr[44] = a(33); // LIP_SUCK_LB <- mouthRollLower
  xr[45] = a(32); // LIP_SUCK_LT <- mouthRollUpper
  xr[46] = a(33); // LIP_SUCK_RB <- mouthRollLower
  xr[47] = a(32); // LIP_SUCK_RT <- mouthRollUpper
  xr[48] = clamp01(a(47) * 0.65 + a(29) * 0.35); // LIP_TIGHTENER_L
  xr[49] = clamp01(a(48) * 0.65 + a(29) * 0.35); // LIP_TIGHTENER_R
  xr[50] = a(36); // LIPS_TOWARD <- mouthClose
  xr[51] = a(45); // LOWER_LIP_DEPRESSOR_L <- mouthLowerDown_L
  xr[52] = a(46); // LOWER_LIP_DEPRESSOR_R <- mouthLowerDown_R
  xr[53] = a(30); // MOUTH_LEFT <- mouthLeft
  xr[54] = a(31); // MOUTH_RIGHT <- mouthRight
  xr[61] = a(43); // UPPER_LIP_RAISER_L <- mouthUpperUp_L
  xr[62] = a(44); // UPPER_LIP_RAISER_R <- mouthUpperUp_R

  // 5 Tongue Channels (63..67)
  xr[63] = clamp01(tongue?.out ?? a(51));
  xr[64] = clamp01(tongue?.left ?? 0);
  xr[65] = clamp01(tongue?.right ?? 0);
  xr[66] = clamp01(tongue?.up ?? 0);
  xr[67] = clamp01(tongue?.down ?? 0);

  return xr;
}

/**
 * Convert 68 OpenXR blendshapes -> 52 ARKit (Face Cap order) for Blender Faceit.
 * Optional `baseArkit` preserves eye gaze channels if OpenXR gaze channels are masked to 0
 * (as in GNM Expression Mapper v4).
 */
export function openXr68ToArkit52(
  openxr: readonly number[],
  baseArkit?: readonly number[]
): number[] {
  const x = (i: number) => clamp01(openxr[i] ?? 0);
  const out = new Array<number>(52).fill(0);

  // Brows
  out[0] = (x(22) + x(23)) * 0.5; // browInnerUp
  out[1] = x(0);                  // browDown_L
  out[2] = x(1);                  // browDown_R
  out[3] = x(57);                 // browOuterUp_L
  out[4] = x(58);                 // browOuterUp_R

  // Eyes gaze: if OpenXR gaze channels are all zero (GNM expression mapper masks them), preserve baseArkit gaze
  const xrGazeSum = x(14) + x(15) + x(16) + x(17) + x(18) + x(19) + x(20) + x(21);
  if (xrGazeSum < 0.001 && baseArkit && baseArkit.length >= 13) {
    for (let i = 5; i <= 12; i++) {
      out[i] = clamp01(baseArkit[i] ?? 0);
    }
  } else {
    out[5] = x(20);  // eyeLookUp_L
    out[6] = x(21);  // eyeLookUp_R
    out[7] = x(14);  // eyeLookDown_L
    out[8] = x(15);  // eyeLookDown_R
    out[9] = x(18);  // eyeLookIn_L  <- EYES_LOOK_RIGHT_L
    out[10] = x(17); // eyeLookIn_R  <- EYES_LOOK_LEFT_R
    out[11] = x(16); // eyeLookOut_L <- EYES_LOOK_LEFT_L
    out[12] = x(19); // eyeLookOut_R <- EYES_LOOK_RIGHT_R
  }

  out[13] = x(12); // eyeBlink_L
  out[14] = x(13); // eyeBlink_R
  out[15] = x(28); // eyeSquint_L
  out[16] = x(29); // eyeSquint_R
  out[17] = x(59); // eyeWide_L
  out[18] = x(60); // eyeWide_R

  // Cheeks & Nose
  out[19] = (x(2) + x(3)) * 0.5; // cheekPuff
  out[20] = x(4);                // cheekSquint_L
  out[21] = x(5);                // cheekSquint_R
  out[22] = x(55);               // noseSneer_L
  out[23] = x(56);               // noseSneer_R

  // Jaw
  out[24] = x(24); // jawOpen
  out[25] = x(27); // jawForward
  out[26] = x(25); // jawLeft
  out[27] = x(26); // jawRight

  // Mouth
  out[28] = (x(34) + x(35) + x(36) + x(37)) * 0.25; // mouthFunnel
  out[29] = (x(40) + x(41)) * 0.5;                  // mouthPucker
  out[30] = x(53);                                  // mouthLeft
  out[31] = x(54);                                  // mouthRight
  out[32] = (x(45) + x(47)) * 0.5;                  // mouthRollUpper
  out[33] = (x(44) + x(46)) * 0.5;                  // mouthRollLower
  out[34] = x(9);                                   // mouthShrugUpper
  out[35] = x(8);                                   // mouthShrugLower
  out[36] = x(50);                                  // mouthClose
  out[37] = x(32);                                  // mouthSmile_L
  out[38] = x(33);                                  // mouthSmile_R
  out[39] = x(30);                                  // mouthFrown_L
  out[40] = x(31);                                  // mouthFrown_R
  out[41] = x(10);                                  // mouthDimple_L
  out[42] = x(11);                                  // mouthDimple_R
  out[43] = x(61);                                  // mouthUpperUp_L
  out[44] = x(62);                                  // mouthUpperUp_R
  out[45] = x(51);                                  // mouthLowerDown_L
  out[46] = x(52);                                  // mouthLowerDown_R
  out[47] = x(38);                                  // mouthPress_L
  out[48] = x(39);                                  // mouthPress_R
  out[49] = x(42);                                  // mouthStretch_L
  out[50] = x(43);                                  // mouthStretch_R

  // ARKit only has single tongueOut channel (#51): combine protrusion + lateral/vertical reach
  out[51] = clamp01(Math.max(x(63), (x(64) + x(65) + x(66) + x(67)) * 0.55));

  return out;
}

/**
 * Swap symmetric Left/Right channels in a 68-element OpenXR vector (for mirror mode)
 */
export function swapOpenXr68LeftRight(xr: number[]): void {
  const pairs: [number, number][] = [
    [0, 1],   // browLowerer
    [2, 3],   // cheekPuff
    [4, 5],   // cheekRaiser
    [6, 7],   // cheekSuck
    [10, 11], // dimpler
    [12, 13], // eyesClosed
    [14, 15], // eyesLookDown
    [16, 19], // eyesLookLeft_L <-> eyesLookRight_R
    [17, 18], // eyesLookLeft_R <-> eyesLookRight_L
    [20, 21], // eyesLookUp
    [22, 23], // innerBrowRaiser
    [25, 26], // jawSideways
    [28, 29], // lidTightener
    [30, 31], // lipCornerDepressor
    [32, 33], // lipCornerPuller
    [34, 36], // lipFunneler LB/RB
    [35, 37], // lipFunneler LT/RT
    [38, 39], // lipPressor
    [40, 41], // lipPucker
    [42, 43], // lipStretcher
    [44, 46], // lipSuck LB/RB
    [45, 47], // lipSuck LT/RT
    [48, 49], // lipTightener
    [51, 52], // lowerLipDepressor
    [53, 54], // mouthLeft / Right
    [55, 56], // noseWrinkler
    [57, 58], // outerBrowRaiser
    [59, 60], // upperLidRaiser
    [61, 62], // upperLipRaiser
    [64, 65], // tongueLeft / tongueRight
  ];

  for (const [l, r] of pairs) {
    const tmp = xr[l];
    xr[l] = xr[r];
    xr[r] = tmp;
  }
}
