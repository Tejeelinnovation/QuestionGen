export interface SelectOption {
  value: string;
  label: string;
  category?: string;
  searchTags?: string[];
}

/**
 * Comprehensive list of Indian Education Boards categorized into
 * National, State Boards (covering all states and UTs), and International.
 */
export const INDIAN_BOARDS: SelectOption[] = [
  // --- National Boards ---
  {
    value: 'CBSE',
    label: 'CBSE — Central Board of Secondary Education',
    category: 'National Boards',
    searchTags: ['cbse', 'central', 'delhi', 'national', 'all india'],
  },
  {
    value: 'CISCE / ICSE / ISC',
    label: 'CISCE — Council for the Indian School Certificate Examinations (ICSE / ISC)',
    category: 'National Boards',
    searchTags: ['cisce', 'icse', 'isc', 'council', 'national', 'delhi'],
  },
  {
    value: 'NIOS',
    label: 'NIOS — National Institute of Open Schooling',
    category: 'National Boards',
    searchTags: ['nios', 'open', 'distance', 'national'],
  },

  // --- State Boards ---
  {
    value: 'BSEAP (Andhra Pradesh)',
    label: 'Andhra Pradesh — BSEAP / BIEAP (Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['andhra pradesh', 'bseap', 'bieap', 'amaravati', 'hyderabad', 'ap'],
  },
  {
    value: 'SEBA / AHSEC (Assam)',
    label: 'Assam — SEBA / AHSEC (Secondary Education Board of Assam)',
    category: 'State Boards',
    searchTags: ['assam', 'seba', 'ahsec', 'guwahati', 'dispur'],
  },
  {
    value: 'BSEB (Bihar)',
    label: 'Bihar — BSEB (Bihar School Examination Board)',
    category: 'State Boards',
    searchTags: ['bihar', 'bseb', 'patna'],
  },
  {
    value: 'CGBSE (Chhattisgarh)',
    label: 'Chhattisgarh — CGBSE (Chhattisgarh Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['chhattisgarh', 'cgbse', 'raipur'],
  },
  {
    value: 'GBSHSE (Goa)',
    label: 'Goa — GBSHSE (Goa Board of Secondary & Higher Secondary Education)',
    category: 'State Boards',
    searchTags: ['goa', 'gbshse', 'panaji'],
  },
  {
    value: 'GSEB (Gujarat)',
    label: 'Gujarat — GSEB (Gujarat Secondary & Higher Secondary Education Board)',
    category: 'State Boards',
    searchTags: ['gujarat', 'gseb', 'gandhinagar', 'ahmedabad'],
  },
  {
    value: 'HBSE (Haryana)',
    label: 'Haryana — HBSE / BSEH (Board of School Education Haryana)',
    category: 'State Boards',
    searchTags: ['haryana', 'hbse', 'bseh', 'bhiwani', 'chandigarh'],
  },
  {
    value: 'HPBOSE (Himachal Pradesh)',
    label: 'Himachal Pradesh — HPBOSE (Himachal Pradesh Board of School Education)',
    category: 'State Boards',
    searchTags: ['himachal pradesh', 'hpbose', 'dharamshala', 'shimla', 'hp'],
  },
  {
    value: 'JKBOSE (Jammu & Kashmir)',
    label: 'Jammu & Kashmir — JKBOSE (J&K State Board of School Education)',
    category: 'State Boards',
    searchTags: ['jammu', 'kashmir', 'jkbose', 'srinagar', 'jk'],
  },
  {
    value: 'JAC (Jharkhand)',
    label: 'Jharkhand — JAC (Jharkhand Academic Council)',
    category: 'State Boards',
    searchTags: ['jharkhand', 'jac', 'ranchi'],
  },
  {
    value: 'KSEAB (Karnataka)',
    label: 'Karnataka — KSEAB (Karnataka School Examination & Assessment Board)',
    category: 'State Boards',
    searchTags: ['karnataka', 'kseab', 'kseeb', 'bangalore', 'bengaluru'],
  },
  {
    value: 'KBPE (Kerala)',
    label: 'Kerala — KBPE / DHSE Kerala (Kerala State Board)',
    category: 'State Boards',
    searchTags: ['kerala', 'kbpe', 'dhse', 'thiruvananthapuram', 'sslc'],
  },
  {
    value: 'MPBSE (Madhya Pradesh)',
    label: 'Madhya Pradesh — MPBSE (Madhya Pradesh Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['madhya pradesh', 'mpbse', 'bhopal', 'mp'],
  },
  {
    value: 'MSBSHSE (Maharashtra)',
    label: 'Maharashtra — MSBSHSE (Maharashtra State Board - SSC & HSC)',
    category: 'State Boards',
    searchTags: ['maharashtra', 'msbshse', 'pune', 'mumbai', 'ssc', 'hsc'],
  },
  {
    value: 'BSEM (Manipur)',
    label: 'Manipur — BSEM / COHSEM (Board of Secondary Education Manipur)',
    category: 'State Boards',
    searchTags: ['manipur', 'bsem', 'cohsem', 'imphal'],
  },
  {
    value: 'MBOSE (Meghalaya)',
    label: 'Meghalaya — MBOSE (Meghalaya Board of School Education)',
    category: 'State Boards',
    searchTags: ['meghalaya', 'mbose', 'shillong', 'tura'],
  },
  {
    value: 'MBSE (Mizoram)',
    label: 'Mizoram — MBSE (Mizoram Board of School Education)',
    category: 'State Boards',
    searchTags: ['mizoram', 'mbse', 'aizawl'],
  },
  {
    value: 'NBSE (Nagaland)',
    label: 'Nagaland — NBSE (Nagaland Board of School Education)',
    category: 'State Boards',
    searchTags: ['nagaland', 'nbse', 'kohima'],
  },
  {
    value: 'BSE Odisha',
    label: 'Odisha — BSE Odisha / CHSE Odisha (Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['odisha', 'orissa', 'bse odisha', 'chse', 'bhubaneswar', 'cuttack'],
  },
  {
    value: 'PSEB (Punjab)',
    label: 'Punjab — PSEB (Punjab School Education Board)',
    category: 'State Boards',
    searchTags: ['punjab', 'pseb', 'mohali', 'chandigarh'],
  },
  {
    value: 'RBSE (Rajasthan)',
    label: 'Rajasthan — RBSE / BSER (Board of Secondary Education Rajasthan)',
    category: 'State Boards',
    searchTags: ['rajasthan', 'rbse', 'bser', 'ajmer', 'jaipur'],
  },
  {
    value: 'TNBSE (Tamil Nadu)',
    label: 'Tamil Nadu — TNBSE / DGE (Tamil Nadu State Board)',
    category: 'State Boards',
    searchTags: ['tamil nadu', 'tnbse', 'tndge', 'chennai', 'tn'],
  },
  {
    value: 'TSBIE / BSE Telangana',
    label: 'Telangana — TSBIE / BSE Telangana (State Board)',
    category: 'State Boards',
    searchTags: ['telangana', 'tsbie', 'bse telangana', 'hyderabad', 'ts'],
  },
  {
    value: 'TBSE (Tripura)',
    label: 'Tripura — TBSE (Tripura Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['tripura', 'tbse', 'agartala'],
  },
  {
    value: 'UPMSP (Uttar Pradesh)',
    label: 'Uttar Pradesh — UPMSP (UP Board - Madhyamik Shiksha Parishad)',
    category: 'State Boards',
    searchTags: ['uttar pradesh', 'upmsp', 'up board', 'prayagraj', 'allahabad', 'lucknow', 'up'],
  },
  {
    value: 'UBSE (Uttarakhand)',
    label: 'Uttarakhand — UBSE (Uttarakhand Board of School Education)',
    category: 'State Boards',
    searchTags: ['uttarakhand', 'ubse', 'ramnagar', 'dehradun', 'uk'],
  },
  {
    value: 'WBBSE (West Bengal)',
    label: 'West Bengal — WBBSE / WBCHSE (West Bengal Board of Secondary Education)',
    category: 'State Boards',
    searchTags: ['west bengal', 'wbbse', 'wbchse', 'kolkata', 'wb', 'madhyamik'],
  },

  // --- International Boards in India ---
  {
    value: 'Cambridge International (CAIE / IGCSE)',
    label: 'Cambridge Assessment International Education (CAIE / IGCSE)',
    category: 'International Boards',
    searchTags: ['cambridge', 'caie', 'igcse', 'a levels', 'olevel', 'cie', 'international'],
  },
  {
    value: 'International Baccalaureate (IB)',
    label: 'International Baccalaureate (IB — PYP / MYP / DP)',
    category: 'International Boards',
    searchTags: ['international baccalaureate', 'ib', 'pyp', 'myp', 'dp', 'geneva', 'international'],
  },
  {
    value: 'Pearson Edexcel',
    label: 'Pearson Edexcel India',
    category: 'International Boards',
    searchTags: ['pearson', 'edexcel', 'international', 'uk'],
  },

  // --- Other / Autonomous ---
  {
    value: 'Autonomous / Other',
    label: 'Autonomous / Other Indian Board',
    category: 'Other',
    searchTags: ['autonomous', 'other', 'custom', 'private'],
  },
];

/**
 * Curricula commonly adopted by Indian schools.
 */
export const INDIAN_CURRICULA: SelectOption[] = [
  {
    value: 'NCERT',
    label: 'NCERT (National Council of Educational Research and Training)',
    category: 'National Standard',
    searchTags: ['ncert', 'national', 'standard', 'cbse'],
  },
  {
    value: 'CBSE Syllabus',
    label: 'CBSE Curriculum (Aligned with NCERT & NEP 2020)',
    category: 'National Standard',
    searchTags: ['cbse', 'syllabus', 'curriculum', 'nep'],
  },
  {
    value: 'ICSE / ISC Syllabus',
    label: 'CISCE / ICSE / ISC Prescribed Curriculum',
    category: 'National Standard',
    searchTags: ['icse', 'isc', 'cisce', 'council'],
  },
  {
    value: 'State Board Syllabus (SCERT)',
    label: 'State SCERT Syllabus (State-Specific Curriculum)',
    category: 'State Standard',
    searchTags: ['scert', 'state board', 'state syllabus', 'regional'],
  },
  {
    value: 'Cambridge Curriculum (CIPP / IGCSE / A-Levels)',
    label: 'Cambridge International Curriculum',
    category: 'International',
    searchTags: ['cambridge', 'cipp', 'igcse', 'a-levels', 'checkpoints'],
  },
  {
    value: 'IB Curriculum (PYP / MYP / DP)',
    label: 'IB Continuum Curriculum (PYP / MYP / DP)',
    category: 'International',
    searchTags: ['ib', 'pyp', 'myp', 'dp', 'international baccalaureate'],
  },
  {
    value: 'NIOS Curriculum',
    label: 'NIOS Open School Curriculum',
    category: 'Open Schooling',
    searchTags: ['nios', 'open', 'distance'],
  },
  {
    value: 'NEP 2020 Competency-Based',
    label: 'NEP 2020 Competency-Based Curriculum',
    category: 'National Standard',
    searchTags: ['nep', 'nep 2020', 'competency', 'foundational'],
  },
  {
    value: 'School-Defined / Custom Syllabus',
    label: 'School-Defined / Custom Syllabus',
    category: 'Custom',
    searchTags: ['custom', 'school', 'internal', 'private'],
  },
];

/**
 * PYQ-aligned Education Boards (short canonical codes that match Global Board Stock
 * and institution uploads, alongside Indian National, State, and International boards).
 */
export const PYQ_BOARD_OPTIONS: SelectOption[] = [
  // --- Primary Gujarat & National Boards ---
  {
    value: 'CBSE',
    label: 'CBSE — Central Board of Secondary Education',
    category: 'Popular Boards',
    searchTags: ['cbse', 'ncert', 'central', 'delhi', 'national'],
  },
  {
    value: 'GSEB',
    label: 'GSEB — Gujarat Secondary & Higher Secondary Education Board',
    category: 'Popular Boards',
    searchTags: ['gseb', 'gujarat', 'ssc', 'hsc', 'gandhinagar', 'ahmedabad'],
  },
  {
    value: 'ICSE',
    label: 'ICSE — Indian Certificate of Secondary Education (CISCE Class 10)',
    category: 'National Boards',
    searchTags: ['icse', 'cisce', 'council'],
  },
  {
    value: 'ISC',
    label: 'ISC — Indian School Certificate (CISCE Class 12)',
    category: 'National Boards',
    searchTags: ['isc', 'cisce', 'council'],
  },
  {
    value: 'NIOS',
    label: 'NIOS — National Institute of Open Schooling',
    category: 'National Boards',
    searchTags: ['nios', 'open', 'distance'],
  },

  // --- Major State Boards ---
  {
    value: 'MSBSHSE',
    label: 'Maharashtra — MSBSHSE (SSC / HSC)',
    category: 'State Boards',
    searchTags: ['maharashtra', 'msbshse', 'ssc', 'hsc', 'mumbai', 'pune'],
  },
  {
    value: 'RBSE',
    label: 'Rajasthan — RBSE / BSER',
    category: 'State Boards',
    searchTags: ['rajasthan', 'rbse', 'bser', 'ajmer', 'jaipur'],
  },
  {
    value: 'UPMSP',
    label: 'Uttar Pradesh — UPMSP (UP Board)',
    category: 'State Boards',
    searchTags: ['uttar pradesh', 'upmsp', 'up board', 'prayagraj'],
  },
  {
    value: 'MPBSE',
    label: 'Madhya Pradesh — MPBSE',
    category: 'State Boards',
    searchTags: ['madhya pradesh', 'mpbse', 'bhopal', 'mp'],
  },
  {
    value: 'KSEAB',
    label: 'Karnataka — KSEAB (SSLC / PUC)',
    category: 'State Boards',
    searchTags: ['karnataka', 'kseab', 'kseeb', 'puc', 'sslc'],
  },
  {
    value: 'TNBSE',
    label: 'Tamil Nadu — TNBSE / DGE',
    category: 'State Boards',
    searchTags: ['tamil nadu', 'tnbse', 'chennai'],
  },
  {
    value: 'BSEB',
    label: 'Bihar — BSEB',
    category: 'State Boards',
    searchTags: ['bihar', 'bseb', 'patna'],
  },
  {
    value: 'WBBSE',
    label: 'West Bengal — WBBSE / WBCHSE',
    category: 'State Boards',
    searchTags: ['west bengal', 'wbbse', 'wbchse', 'kolkata'],
  },
  {
    value: 'HBSE',
    label: 'Haryana — HBSE / BSEH',
    category: 'State Boards',
    searchTags: ['haryana', 'hbse', 'bseh'],
  },
  {
    value: 'PSEB',
    label: 'Punjab — PSEB',
    category: 'State Boards',
    searchTags: ['punjab', 'pseb'],
  },
  {
    value: 'KBPE',
    label: 'Kerala — KBPE / DHSE',
    category: 'State Boards',
    searchTags: ['kerala', 'kbpe', 'dhse'],
  },
  {
    value: 'BSEAP',
    label: 'Andhra Pradesh — BSEAP / BIEAP',
    category: 'State Boards',
    searchTags: ['andhra pradesh', 'bseap', 'bieap'],
  },
  {
    value: 'TSBIE',
    label: 'Telangana — TSBIE / BSE Telangana',
    category: 'State Boards',
    searchTags: ['telangana', 'tsbie'],
  },

  // --- International Boards ---
  {
    value: 'CAIE / IGCSE',
    label: 'Cambridge International (CAIE / IGCSE / A-Levels)',
    category: 'International Boards',
    searchTags: ['cambridge', 'caie', 'igcse', 'olevel', 'a levels'],
  },
  {
    value: 'IB',
    label: 'International Baccalaureate (IB — PYP / MYP / DP)',
    category: 'International Boards',
    searchTags: ['ib', 'international baccalaureate', 'myp', 'dp'],
  },
];

/**
 * Standard academic Class / Std choices for Past Year Question Papers.
 */
export const PYQ_STANDARD_OPTIONS: SelectOption[] = Array.from({ length: 12 }, (_, idx) => {
  const std = idx + 1;
  return {
    value: String(std),
    label: `Class ${std} (Std ${std})`,
    category: std >= 8 ? 'Secondary & Higher Secondary' : 'Primary & Middle',
    searchTags: [String(std), `class ${std}`, `std ${std}`, `${std}th`],
  };
});

/**
 * Standard exam languages / mediums supported across Indian boards.
 */
export const PYQ_LANGUAGE_OPTIONS: SelectOption[] = [
  {
    value: 'English',
    label: 'English',
    category: 'Primary Mediums',
    searchTags: ['english', 'eng', 'em'],
  },
  {
    value: 'Gujarati',
    label: 'Gujarati (ગુજરાતી)',
    category: 'Primary Mediums',
    searchTags: ['gujarati', 'guj', 'gm', 'gseb'],
  },
  {
    value: 'Hindi',
    label: 'Hindi (हिन्दी)',
    category: 'Primary Mediums',
    searchTags: ['hindi', 'hin', 'hm'],
  },
  {
    value: 'Sanskrit',
    label: 'Sanskrit (संस्कृतम्)',
    category: 'Regional & Classical',
    searchTags: ['sanskrit', 'skt'],
  },
  {
    value: 'Marathi',
    label: 'Marathi (मराठी)',
    category: 'Regional & Classical',
    searchTags: ['marathi'],
  },
  {
    value: 'Tamil',
    label: 'Tamil',
    category: 'Regional & Classical',
    searchTags: ['tamil'],
  },
  {
    value: 'Telugu',
    label: 'Telugu',
    category: 'Regional & Classical',
    searchTags: ['telugu'],
  },
  {
    value: 'Kannada',
    label: 'Kannada',
    category: 'Regional & Classical',
    searchTags: ['kannada'],
  },
  {
    value: 'Bengali',
    label: 'Bengali',
    category: 'Regional & Classical',
    searchTags: ['bengali'],
  },
  {
    value: 'Urdu',
    label: 'Urdu',
    category: 'Regional & Classical',
    searchTags: ['urdu'],
  },
  {
    value: 'Punjabi',
    label: 'Punjabi',
    category: 'Regional & Classical',
    searchTags: ['punjabi'],
  },
  {
    value: 'Bilingual (English + Hindi)',
    label: 'Bilingual (English + Hindi)',
    category: 'Bilingual',
    searchTags: ['bilingual', 'english', 'hindi'],
  },
];

/** Extract a positive integer Class / Std value (e.g. "10" or "Class 13" -> 13). */
export function parseStandardValue(raw: string): number | null {
  const match = String(raw || '').match(/\d+/);
  if (!match) return null;
  const num = parseInt(match[0], 10);
  if (!Number.isFinite(num) || num < 1 || num > 99) return null;
  return num;
}

/** Extract strictly a school standard 1-12 when the string represents a school class. */
export function parseSchoolStandard(raw: string): number | null {
  const m = String(raw || '').trim().match(/^(?:class|std\.?|standard|grade)?\s*([1-9]|1[0-2])$/i);
  return m ? parseInt(m[1], 10) : null;
}

export type InstitutionType = 'SCHOOL' | 'COLLEGE' | 'COACHING' | 'HYBRID';
export type ClassLevelType = 'SCHOOL' | 'COLLEGE' | 'COACHING' | 'CUSTOM';

export const INSTITUTION_TYPE_OPTIONS: { value: InstitutionType; label: string; description: string }[] = [
  { value: 'SCHOOL', label: 'School (K-12)', description: 'Classes 1-12 with sections & school boards' },
  { value: 'COLLEGE', label: 'College / University', description: 'Degrees, programs, semesters & years' },
  { value: 'COACHING', label: 'Coaching / Competitive', description: 'JEE, NEET, GATE, UPSC & target batches' },
  { value: 'HYBRID', label: 'Multi-Track (All)', description: 'School, College, Coaching & custom cohorts' },
];

export const UNIVERSITY_AND_EXAM_BOARDS: SelectOption[] = [
  // --- Universities & Higher Education ---
  {
    value: 'Autonomous College / University',
    label: 'Autonomous College / University',
    category: 'College & University',
    searchTags: ['autonomous', 'college', 'university', 'degree', 'ug', 'pg'],
  },
  {
    value: 'UGC / NEP 2020 Higher Education',
    label: 'UGC / NEP 2020 (FYUGP / CBCS)',
    category: 'College & University',
    searchTags: ['ugc', 'nep', 'cbcs', 'fyugp', 'university', 'college'],
  },
  {
    value: 'AICTE',
    label: 'AICTE — Technical & Engineering Curriculum',
    category: 'College & University',
    searchTags: ['aicte', 'btech', 'be', 'engineering', 'polytechnic', 'diploma'],
  },
  {
    value: 'GTU (Gujarat Technological University)',
    label: 'GTU — Gujarat Technological University',
    category: 'College & University',
    searchTags: ['gtu', 'gujarat', 'engineering', 'btech', 'diploma'],
  },
  {
    value: 'Mumbai University',
    label: 'University of Mumbai',
    category: 'College & University',
    searchTags: ['mumbai', 'mu', 'maharashtra', 'bcom', 'bsc', 'btech'],
  },
  {
    value: 'SPPU (Pune University)',
    label: 'SPPU — Savitribai Phule Pune University',
    category: 'College & University',
    searchTags: ['sppu', 'pune', 'maharashtra', 'university'],
  },
  {
    value: 'VTU (Visvesvaraya Technological University)',
    label: 'VTU — Visvesvaraya Technological University (Karnataka)',
    category: 'College & University',
    searchTags: ['vtu', 'karnataka', 'belagavi', 'engineering'],
  },
  {
    value: 'Anna University',
    label: 'Anna University (Tamil Nadu)',
    category: 'College & University',
    searchTags: ['anna', 'chennai', 'tamil nadu', 'engineering'],
  },
  {
    value: 'Delhi University (DU)',
    label: 'University of Delhi (DU)',
    category: 'College & University',
    searchTags: ['du', 'delhi university', 'cuet', 'ug', 'pg'],
  },
  {
    value: 'AKTU (UP Technical University)',
    label: 'AKTU — Dr. A.P.J. Abdul Kalam Technical University',
    category: 'College & University',
    searchTags: ['aktu', 'up', 'lucknow', 'btech'],
  },
  {
    value: 'JNTU (Hyderabad / Kakinada)',
    label: 'JNTU — Jawaharlal Nehru Technological University',
    category: 'College & University',
    searchTags: ['jntu', 'jntuh', 'jntuk', 'telangana', 'andhra'],
  },
  {
    value: 'MAKAUT (West Bengal)',
    label: 'MAKAUT — Maulana Abul Kalam Azad University of Technology',
    category: 'College & University',
    searchTags: ['makaut', 'wbut', 'west bengal', 'kolkata'],
  },

  // --- Competitive & Coaching Exam Bodies ---
  {
    value: 'NTA (JEE / NEET / CUET)',
    label: 'NTA — National Testing Agency (JEE / NEET / CUET)',
    category: 'Coaching & Competitive',
    searchTags: ['nta', 'jee', 'neet', 'cuet', 'competitive', 'coaching'],
  },
  {
    value: 'IITs / IISc (GATE / JAM)',
    label: 'IITs / IISc (GATE / IIT-JAM)',
    category: 'Coaching & Competitive',
    searchTags: ['gate', 'iit', 'iisc', 'jam', 'engineering', 'pg'],
  },
  {
    value: 'UPSC / State PSC',
    label: 'UPSC / State Public Service Commission',
    category: 'Coaching & Competitive',
    searchTags: ['upsc', 'ias', 'ips', 'pcs', 'psc', 'civil services'],
  },
  {
    value: 'ICAI / ICSI / CMA',
    label: 'ICAI / ICSI / ICMAI (CA / CS / CMA)',
    category: 'Coaching & Competitive',
    searchTags: ['ca', 'icai', 'cs', 'icsi', 'cma', 'commerce', 'chartered'],
  },
  {
    value: 'SSC / Banking / Railway',
    label: 'SSC / IBPS Banking / RRB',
    category: 'Coaching & Competitive',
    searchTags: ['ssc', 'ibps', 'sbi', 'rrb', 'banking', 'aptitude'],
  },
];

export const ALL_EDUCATION_BOARDS: SelectOption[] = [
  ...INDIAN_BOARDS,
  ...UNIVERSITY_AND_EXAM_BOARDS,
];

export const ALL_PYQ_BOARD_OPTIONS: SelectOption[] = [
  ...PYQ_BOARD_OPTIONS,
  ...UNIVERSITY_AND_EXAM_BOARDS,
];

export const ALL_CURRICULA: SelectOption[] = [
  ...INDIAN_CURRICULA,
  {
    value: 'University CBCS / Semester Syllabus',
    label: 'University CBCS / Semester-Based Syllabus',
    category: 'College & University',
    searchTags: ['cbcs', 'semester', 'university', 'college', 'credit'],
  },
  {
    value: 'NEP 2020 FYUGP (4-Year UG)',
    label: 'NEP 2020 Four-Year Undergraduate Programme (FYUGP)',
    category: 'College & University',
    searchTags: ['nep', 'fyugp', 'ug', 'honours', 'college'],
  },
  {
    value: 'AICTE Model Engineering Curriculum',
    label: 'AICTE Model Curriculum (B.Tech / Diploma)',
    category: 'College & University',
    searchTags: ['aicte', 'btech', 'engineering', 'diploma'],
  },
  {
    value: 'Competitive Exam Syllabus (JEE / NEET / GATE / UPSC)',
    label: 'Competitive Exam Syllabus (JEE / NEET / GATE / UPSC)',
    category: 'Coaching & Competitive',
    searchTags: ['jee', 'neet', 'gate', 'upsc', 'cuet', 'coaching', 'competitive'],
  },
];

export const COLLEGE_PROGRAM_OPTIONS: SelectOption[] = [
  { value: 'B.Tech CSE', label: 'B.Tech — Computer Science & Engineering (CSE)', category: 'Engineering & Tech', searchTags: ['btech', 'cse', 'cs', 'computer', 'engineering'] },
  { value: 'B.Tech IT', label: 'B.Tech — Information Technology (IT)', category: 'Engineering & Tech', searchTags: ['btech', 'it', 'engineering'] },
  { value: 'B.Tech AI & DS', label: 'B.Tech — AI & Data Science', category: 'Engineering & Tech', searchTags: ['btech', 'ai', 'ml', 'ds', 'data science'] },
  { value: 'B.Tech ECE', label: 'B.Tech — Electronics & Communication (ECE)', category: 'Engineering & Tech', searchTags: ['btech', 'ece', 'electronics'] },
  { value: 'B.Tech EE', label: 'B.Tech — Electrical Engineering (EE)', category: 'Engineering & Tech', searchTags: ['btech', 'ee', 'electrical'] },
  { value: 'B.Tech ME', label: 'B.Tech — Mechanical Engineering (ME)', category: 'Engineering & Tech', searchTags: ['btech', 'me', 'mechanical'] },
  { value: 'B.Tech CE', label: 'B.Tech — Civil Engineering (CE)', category: 'Engineering & Tech', searchTags: ['btech', 'ce', 'civil'] },
  { value: 'B.E.', label: 'B.E. — Bachelor of Engineering', category: 'Engineering & Tech', searchTags: ['be', 'engineering'] },
  { value: 'BCA', label: 'BCA — Bachelor of Computer Applications', category: 'Computer & Science', searchTags: ['bca', 'computer'] },
  { value: 'MCA', label: 'MCA — Master of Computer Applications', category: 'Computer & Science', searchTags: ['mca', 'pg', 'computer'] },
  { value: 'B.Sc', label: 'B.Sc — Bachelor of Science', category: 'Computer & Science', searchTags: ['bsc', 'science', 'physics', 'chemistry', 'math'] },
  { value: 'M.Sc', label: 'M.Sc — Master of Science', category: 'Computer & Science', searchTags: ['msc', 'pg', 'science'] },
  { value: 'B.Com', label: 'B.Com — Bachelor of Commerce', category: 'Commerce & Management', searchTags: ['bcom', 'commerce', 'accounts'] },
  { value: 'M.Com', label: 'M.Com — Master of Commerce', category: 'Commerce & Management', searchTags: ['mcom', 'pg', 'commerce'] },
  { value: 'BBA', label: 'BBA — Bachelor of Business Administration', category: 'Commerce & Management', searchTags: ['bba', 'management', 'business'] },
  { value: 'MBA', label: 'MBA — Master of Business Administration', category: 'Commerce & Management', searchTags: ['mba', 'pg', 'management'] },
  { value: 'BA', label: 'BA — Bachelor of Arts', category: 'Arts, Law & Medical', searchTags: ['ba', 'arts', 'humanities'] },
  { value: 'MA', label: 'MA — Master of Arts', category: 'Arts, Law & Medical', searchTags: ['ma', 'pg', 'arts'] },
  { value: 'B.Pharm', label: 'B.Pharm — Bachelor of Pharmacy', category: 'Arts, Law & Medical', searchTags: ['bpharm', 'pharmacy'] },
  { value: 'MBBS', label: 'MBBS — Medicine & Surgery', category: 'Arts, Law & Medical', searchTags: ['mbbs', 'medical'] },
  { value: 'LLB', label: 'LLB / BA LLB — Law', category: 'Arts, Law & Medical', searchTags: ['llb', 'law'] },
  { value: 'Diploma / Polytechnic', label: 'Diploma / Polytechnic Engineering', category: 'Engineering & Tech', searchTags: ['diploma', 'polytechnic'] },
  { value: 'M.Tech', label: 'M.Tech — Master of Technology', category: 'Engineering & Tech', searchTags: ['mtech', 'pg', 'engineering'] },
];

export const COLLEGE_TERM_OPTIONS: SelectOption[] = [
  ...Array.from({ length: 8 }, (_, i) => ({
    value: `Sem ${i + 1}`,
    label: `Semester ${i + 1} (Sem ${i + 1})`,
    category: 'Semesters',
    searchTags: [`sem ${i + 1}`, `semester ${i + 1}`, String(i + 1)],
  })),
  { value: 'Year 1', label: '1st Year (FY / Year 1)', category: 'Academic Years', searchTags: ['year 1', '1st year', 'fy', 'first year'] },
  { value: 'Year 2', label: '2nd Year (SY / Year 2)', category: 'Academic Years', searchTags: ['year 2', '2nd year', 'sy', 'second year'] },
  { value: 'Year 3', label: '3rd Year (TY / Year 3)', category: 'Academic Years', searchTags: ['year 3', '3rd year', 'ty', 'third year'] },
  { value: 'Year 4', label: '4th Year (Final Year)', category: 'Academic Years', searchTags: ['year 4', '4th year', 'final year'] },
];

export const COACHING_PROGRAM_OPTIONS: SelectOption[] = [
  { value: 'JEE Main & Advanced', label: 'JEE Main & Advanced (Engineering)', category: 'Engineering & Medical', searchTags: ['jee', 'iit', 'nit', 'engineering'] },
  { value: 'NEET UG', label: 'NEET UG (Medical)', category: 'Engineering & Medical', searchTags: ['neet', 'medical', 'mbbs', 'aiims'] },
  { value: 'GATE', label: 'GATE (Graduate Aptitude Test in Engineering)', category: 'Postgraduate & Tech', searchTags: ['gate', 'iit', 'psu', 'mtech'] },
  { value: 'IIT-JAM', label: 'IIT-JAM (M.Sc Entrance)', category: 'Postgraduate & Tech', searchTags: ['jam', 'msc', 'iit'] },
  { value: 'UPSC CSE', label: 'UPSC CSE (IAS / IPS / Civil Services)', category: 'Civil Services & Govt', searchTags: ['upsc', 'ias', 'ips', 'civil services'] },
  { value: 'State PSC', label: 'State PSC / PCS', category: 'Civil Services & Govt', searchTags: ['psc', 'pcs', 'gpsc', 'mpsc', 'uppsc'] },
  { value: 'CUET UG', label: 'CUET UG (Central University Entrance)', category: 'University & Management', searchTags: ['cuet', 'du', 'university'] },
  { value: 'CAT', label: 'CAT (IIM / MBA Entrance)', category: 'University & Management', searchTags: ['cat', 'mba', 'iim', 'xat'] },
  { value: 'CLAT', label: 'CLAT (Law Entrance)', category: 'University & Management', searchTags: ['clat', 'nlu', 'law'] },
  { value: 'CA', label: 'CA (Chartered Accountancy — ICAI)', category: 'Commerce & Finance', searchTags: ['ca', 'icai', 'chartered accountant'] },
  { value: 'SSC / Banking', label: 'SSC / IBPS Banking / Railway', category: 'Civil Services & Govt', searchTags: ['ssc', 'cgl', 'ibps', 'banking', 'rrb'] },
  { value: 'NDA / CDS', label: 'NDA / CDS (Defence)', category: 'Civil Services & Govt', searchTags: ['nda', 'cds', 'defence'] },
  { value: 'Foundation (Olympiad / NTSE)', label: 'Foundation (Olympiad / NTSE / Junior)', category: 'Foundation', searchTags: ['foundation', 'olympiad', 'ntse'] },
];

export const COACHING_TERM_OPTIONS: SelectOption[] = [
  { value: '2026 Target', label: '2026 Target Batch', category: 'Target Batches', searchTags: ['2026', 'target'] },
  { value: '2027 Target', label: '2027 Target Batch', category: 'Target Batches', searchTags: ['2027', 'target'] },
  { value: 'Dropper / Repeater', label: 'Dropper / Repeater Batch', category: 'Target Batches', searchTags: ['dropper', 'repeater'] },
  { value: '11th + Target', label: 'Class 11 + Integrated Target', category: 'Integrated', searchTags: ['11th', 'integrated'] },
  { value: '12th + Target', label: 'Class 12 + Integrated Target', category: 'Integrated', searchTags: ['12th', 'integrated'] },
  { value: 'Foundation', label: 'Foundation Batch', category: 'Stages', searchTags: ['foundation'] },
  { value: 'Prelims', label: 'Prelims Stage', category: 'Stages', searchTags: ['prelims'] },
  { value: 'Mains', label: 'Mains Stage', category: 'Stages', searchTags: ['mains'] },
  { value: 'Crash Course', label: 'Crash Course / Revision', category: 'Stages', searchTags: ['crash', 'revision'] },
  { value: 'Test Series', label: 'Test Series Cohort', category: 'Stages', searchTags: ['test series'] },
];

export const ACADEMIC_LEVEL_OPTIONS: SelectOption[] = [
  ...PYQ_STANDARD_OPTIONS.map((opt) => ({
    value: `Class ${opt.value}`,
    label: opt.label,
    category: 'School (Class 1-12)',
    searchTags: opt.searchTags,
  })),
  ...COLLEGE_TERM_OPTIONS.map((opt) => ({
    value: opt.value,
    label: `College — ${opt.label}`,
    category: 'College / University',
    searchTags: ['college', 'university', ...(opt.searchTags || [])],
  })),
  { value: 'UG (Undergraduate)', label: 'College — Undergraduate (UG)', category: 'College / University', searchTags: ['ug', 'undergraduate', 'college', 'btech', 'bsc', 'bcom', 'ba'] },
  { value: 'PG (Postgraduate)', label: 'College — Postgraduate (PG)', category: 'College / University', searchTags: ['pg', 'postgraduate', 'college', 'mtech', 'msc', 'mba', 'mca'] },
  { value: 'Diploma / Polytechnic', label: 'College — Diploma / Polytechnic', category: 'College / University', searchTags: ['diploma', 'polytechnic', 'college'] },
  ...COACHING_PROGRAM_OPTIONS.map((opt) => ({
    value: opt.value,
    label: `Coaching — ${opt.label}`,
    category: 'Coaching & Competitive',
    searchTags: ['coaching', 'competitive', ...(opt.searchTags || [])],
  })),
];
