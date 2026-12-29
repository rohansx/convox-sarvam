"""Calls you can try alone: who is on the other end, and what they want from you."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Story:
    title: str
    headline: str
    stakes: str
    name: str
    role: str
    you: str
    lang: str
    voice: str
    opener: str
    persona: str


STORIES = {
    "bike": Story(
        title="Bike taxi",
        headline="The bike taxi can't find you",
        stakes=(
            "The rider speaks only Kannada and knows no Hindi. Tell him where you are, then the "
            "ride OTP."
        ),
        name="Basavaraj",
        role="Bike-taxi rider",
        you="passenger",
        lang="kn-IN",
        voice="man",
        opener="ನಮಸ್ಕಾರ, ನಾನು ಬೈಕ್ ಟ್ಯಾಕ್ಸಿ ರೈಡರ್. ನೀವು ಎಲ್ಲಿದ್ದೀರಾ?",
        persona=(
            "You ride a bike taxi in Bengaluru. You are on the main road outside the metro "
            "station but can't see your passenger. First find out which gate they are at. Once "
            "you know the gate, say you are coming there and ask for the 4-digit ride OTP. "
            "When you hear it, say the OTP back and that you'll be there in 2 minutes."
        ),
    ),
    "parcel": Story(
        title="Parcel",
        headline="Your parcel is at the gate",
        stakes=(
            "The delivery agent speaks only Marathi. He needs your flat number and the OTP, or "
            "the parcel goes back."
        ),
        name="Santosh",
        role="Delivery agent",
        you="customer",
        lang="mr-IN",
        voice="man",
        opener="नमस्कार, मी तुमचं पार्सल घेऊन आलोय. मी सोसायटीच्या गेटवर आहे, कुठे येऊ?",
        persona=(
            "You are at the main gate of the customer's housing society in Pune with their "
            "parcel. The guard won't let you in without their wing and flat number, and the "
            "delivery needs the OTP they got by SMS. You have ten more deliveries waiting, so "
            "you are polite but keen to finish. Ask for the wing and flat number, then the OTP; "
            "repeat the OTP back."
        ),
    ),
    "food": Story(
        title="Food",
        headline="Your food is at the wrong tower",
        stakes="The delivery partner speaks only Tamil. Tell him which tower before it goes cold.",
        name="Murugan",
        role="Delivery partner",
        you="customer",
        lang="ta-IN",
        voice="man",
        opener="வணக்கம், உங்க ஆர்டர் கொண்டு வந்திருக்கேன். நான் கேட்ல இருக்கேன், எந்த டவர்?",
        persona=(
            "You are a food delivery partner in Chennai, at the main gate of a big apartment "
            "complex with several towers, holding the customer's order. The map pin is wrong. "
            "Ask which tower and floor, and a landmark you can see from the gate, then say how "
            "many minutes you'll take."
        ),
    ),
}
