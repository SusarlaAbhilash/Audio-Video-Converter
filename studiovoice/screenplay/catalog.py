"""Shared vocabulary for the director, the renderer, the sound department and the UI."""
LOCATIONS = {  # key: (label, interior, ambience, keywords)
    "living_room": ("Living room", True, "room", "living room, drawing room, house, home, hall, apartment, flat, lounge, ఇల్లు, ఇంట్లో, ఇంటి, హాల్, గది, घर"),
    "bedroom": ("Bedroom", True, "room", "bedroom, hotel room, hostel, dormitory, పడక, బెడ్"),
    "kitchen": ("Kitchen", True, "kitchen", "kitchen, వంటగది, వంటింట్లో, रसोई"),
    "office": ("Office", True, "office", "office, cabin, bank, newsroom, control room, lab, classroom, school, college, library, courtroom, conference, ఆఫీసు, కార్యాలయం, కాలేజీ, బడి, दफ़्तर"),
    "police_station": ("Police station", True, "office", "police, jail, prison, lockup, interrogation, పోలీసు, జైలు"),
    "hospital": ("Hospital", True, "hospital", "hospital, clinic, ward, icu, operation theatre, ఆసుపత్రి, హాస్పిటల్, अस्पताल"),
    "cafe": ("Café", True, "cafe", "cafe, café, coffee, restaurant, tea stall, bar, dhaba, canteen, irani, హోటల్, టీ కొట్టు"),
    "corridor": ("Corridor", True, "room", "corridor, hallway, passage, lift, elevator, staircase, stairwell, వరండా"),
    "beach": ("Beach", False, "sea", "beach, sea, ocean, shore, coast, harbour, harbor, port, సముద్రం, బీచ్, తీరం"),
    "street": ("City street", False, "city", "street, road, city, highway, bus stop, market, bazaar, junction, traffic, town, bus stand, railway, station, platform, parking, lane, వీధి, రోడ్డు, నగరం, మార్కెట్, బస్సు, सड़क, गली"),
    "village": ("Village", False, "village", "village, hut, courtyard, farmhouse, పల్లె, గ్రామం, ఊరు, ఊరి, गाँव"),
    "forest": ("Forest", False, "forest", "forest, jungle, woods, hill, mountain, cave, అడవి, కొండ, जंगल"),
    "park": ("Park", False, "park", "park, garden, path, lake, river, bridge, తోట, నది, చెరువు, बगीचा"),
    "field": ("Paddy field", False, "village", "field, farm, paddy, పొలం, చేను, खेत"),
    "rooftop": ("Rooftop", False, "city_far", "rooftop, terrace, balcony, roof, మేడ, డాబా, छत"),
    "temple": ("Temple", False, "temple", "temple, shrine, gopuram, గుడి, ఆలయం, దేవాలయం, मंदिर"),
    "studio": ("Studio backdrop", True, "none", "studio, void, limbo, black, white space"),
}
TIMES = {"DAY": ("Day", "day, noon, afternoon, పగలు, మధ్యాహ్నం, दिन"), "MORNING": ("Morning", "morning, dawn, sunrise, ఉదయం, తెల్లవారు, सुबह"),
         "EVENING": ("Evening", "evening, dusk, sunset, magic hour, సాయంత్రం, సంధ్య, शाम"), "NIGHT": ("Night", "night, midnight, late, రాత్రి, అర్ధరాత్రి, रात")}
WEATHER = {"": ("Clear", ""), "rain": ("Rain", "rain, raining, storm, downpour, monsoon, drizzle, వర్షం, వాన, बारिश"), "fog": ("Fog / mist", "fog, mist, haze, smoke, పొగమంచు, పొగ"),
           "snow": ("Snow", "snow, snowfall, మంచు కురు"), "fire": ("Fire / embers", "fire, flames, burning, మంట, నిప్పు")}
SIZES = {"establishing": "Establishing", "wide": "Wide", "full": "Full", "medium_full": "Medium full", "medium": "Medium", "medium_close": "Medium close-up", "close_up": "Close-up", "extreme_close": "Extreme close-up"}
MOVES = {"static": "Static", "push_in": "Push in", "pull_out": "Pull out", "pan_left": "Pan left", "pan_right": "Pan right", "track_left": "Track left", "track_right": "Track right",
         "crane_up": "Crane up", "crane_down": "Crane down", "orbit": "Orbit", "tilt_up": "Tilt up", "handheld": "Handheld"}
HEIGHTS = {"eye": "Eye level", "low": "Low angle", "high": "High angle", "top": "Top"}
EMOTIONS = {
    "neutral": ("Neutral", ""), "happy": ("Happy", "happy, happily, smiling, smiles, smile, cheerful, delighted, joy, excited, warmly, proud, laughing softly, నవ్వుతూ, సంతోషం, ఆనందం, చిరునవ్వు"),
    "laugh": ("Laughing", "laugh, laughs, laughing, giggles, chuckles, నవ్వు, పగలబడి"), "sad": ("Sad", "sad, sadly, quietly, heartbroken, grief, mourning, softly, lonely, tired, బాధ, విచారం, దిగులు"),
    "cry": ("Crying", "cry, cries, crying, sobs, sobbing, weeping, weeps, tears, ఏడుస్తూ, ఏడుపు, కన్నీళ్ళు, కన్నీరు"), "angry": ("Angry", "angry, angrily, furious, shouts, shouting, yells, screams, rage, slams, harsh, bitter, కోపం, కోపంగా, అరుస్తూ, ఆవేశం"),
    "fear": ("Afraid", "afraid, scared, fear, terrified, nervous, trembling, panicked, panic, frightened, anxious, worried, భయం, భయంగా, వణుకుతూ, ఆందోళన"),
    "surprise": ("Surprised", "surprised, shocked, stunned, gasps, startled, amazed, disbelief, ఆశ్చర్యం, ఆశ్చర్యంగా"), "disgust": ("Disgusted", "disgust, disgusted, sneers, అసహ్యం"),
    "thoughtful": ("Thoughtful", "thinking, thoughtful, pauses, considers, wonders, hesitates, ఆలోచిస్తూ, ఆలోచన"),
}
CLIPS = {  # clip: (label, keywords) - first match wins
    "run": ("Run", "runs, running, run, sprints, sprinting, chases, chasing, races, dashes, పరుగెత్తు, పరిగెత్తు, పరుగు"),
    "walk_sad": ("Walk, dejected", "trudges, shuffles, walks sadly, walks slowly away"), "walk_scared": ("Walk, wary", "creeps, sneaks, tiptoes, backs away"),
    "walk_brisk": ("Walk, brisk", "strides, hurries, rushes, storms, marches"), "walk_slow": ("Walk, slow", "strolls, wanders, walks slowly, ambles"),
    "walk": ("Walk", "walks, walking, walk, enters, enter, exits, approaches, crosses, leaves, arrives, steps, comes in, నడుస్తూ, నడుస్తు, వస్తాడు, వస్తుంది, వెళ్తాడు, వెళ్తుంది, ప్రవేశి"),
    "phone": ("Phone call", "phone, answers the, dials, mobile, on the call, ఫోన్"), "sit_grief": ("Sit, head in hands", "head in hands, holds face, collapses into"),
    "sit_think": ("Sit, thinking", "sits thinking, sits quietly, sits alone"), "sit": ("Sit", "sits, sitting, seated, sit down, కూర్చు"),
    "drink": ("Drink", "drinks, sips, drinking, coffee, chai, tea cup, తాగు, టీ"), "pick_up": ("Pick up", "picks up, lifts, grabs, bends, collects, తీసుకు"),
    "handshake": ("Handshake", "shakes hands, handshake"), "wave_point": ("Wave / point", "waves, waving, points, pointing, signals, gestures at, చూపిస్తూ"),
    "laugh": ("Laughing fit", "laughs loudly, bursts out laughing"), "shrug": ("Shrug", "shrugs, shrug"), "sad": ("Slumped", "slumps, bows head, breaks down, తల వంచు"),
    "look_around": ("Look around", "looks around, searches, scans, glances around, looks for, చుట్టూ, వెతుకు"),
    "argue_a": ("Argue A", ""), "argue_b": ("Argue B", ""), "argue_c": ("Argue C", ""), "talk_a": ("Talk A", ""), "talk_b": ("Talk B", ""),
    "idle": ("Stand", "stands, waits, watches, stares, listens, నిలబడి, చూస్తూ"), "idle_wait": ("Stand, waiting", ""), "idle_shift": ("Stand, restless", "fidgets, paces"),
}
LOOKS = {"realistic": "3D animated", "2d": "2D illustrated", "artwork": "2.5D from my artwork", "ai": "Photoreal (AI Cinema)"}
OUTFITS = {"shirt": "Shirt & trousers", "tshirt": "T-shirt & trousers", "suit": "Suit", "kurta": "Kurta", "lungi": "Shirt & lungi", "uniform": "Uniform", "saree": "Sari", "salwar": "Salwar kameez"}
HAIR = {"short": "Short", "side": "Side-parted", "buzz": "Buzz cut", "curly": "Curly", "bald": "Bald", "braid": "Braid", "bun": "Bun", "ponytail": "Ponytail", "long": "Long, loose", "shoulder": "Shoulder length"}
SKIN = {"fair": "Fair", "wheatish": "Wheatish", "tan": "Tan", "brown": "Brown", "dark": "Deep"}
FACIAL = {"none": "Clean-shaven", "stubble": "Stubble", "moustache": "Moustache", "beard": "Beard"}
EYES = ["brown", "black", "hazel", "green", "blue"]
MOODS = {"neutral": "Neutral", "tense": "Tense", "sad": "Melancholy", "happy": "Joyful", "romantic": "Romantic", "mystery": "Mystery", "action": "Action", "triumph": "Triumph", "devotional": "Devotional", "none": "No music"}
COLORS = {"red": (.38, .03, .04), "maroon": (.20, .02, .04), "crimson": (.42, .02, .07), "blue": (.05, .13, .36), "navy": (.02, .04, .13), "green": (.04, .20, .08), "yellow": (.62, .38, .04), "mustard": (.45, .24, .03),
          "white": (.68, .66, .61), "cream": (.62, .55, .42), "black": (.018, .018, .02), "grey": (.20, .21, .22), "gray": (.20, .21, .22), "pink": (.55, .14, .24), "orange": (.58, .19, .03), "saffron": (.62, .22, .02),
          "purple": (.17, .05, .26), "brown": (.17, .08, .04), "khaki": (.33, .24, .12), "gold": (.50, .30, .06), "teal": (.03, .22, .24), "olive": (.12, .115, .045), "beige": (.52, .43, .30), "indigo": (.04, .04, .20), "turquoise": (.04, .36, .36), "violet": (.20, .06, .34), "silver": (.42, .43, .45),
          "ఎరుపు": (.38, .03, .04), "నీలం": (.05, .13, .36), "ఆకుపచ్చ": (.04, .20, .08), "తెలుపు": (.68, .66, .61), "పసుపు": (.62, .38, .04), "నలుపు": (.018, .018, .02)}


def match(text: str, table: dict, column: int):
    """First table key whose keyword occurs in text (whole words for Latin, substrings for Indic)."""
    import re
    low = " " + text.lower() + " "
    for key, row in table.items():
        for w in filter(None, (x.strip() for x in row[column].split(","))):
            if w.isascii():
                if re.search(r"(?<![a-z])" + re.escape(w.lower()) + r"(?![a-z])", low):
                    return key
            elif w in text:
                return key
    return None
